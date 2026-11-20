"""Run the local Simulator Board with: python3 simulator_board.py."""
import argparse
import hmac
import json
import os
import plistlib
import queue
import re
import secrets
import stat
import socket
import subprocess
import sys
import threading
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
SDK = Path.home() / "Library/Android/sdk"
ADB = str(SDK / "platform-tools/adb")
EMULATOR = str(SDK / "emulator/emulator")
XCRUN = "/usr/bin/xcrun"
UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
AVD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}")
SERIAL = re.compile(r"emulator-[0-9]{4,5}")
PRESETS = {"compact": "720x1280", "standard": "1080x1920", "tall": "1080x2400", "tablet": "1600x2560", "reset": "reset"}
EMBEDDED_ASSETS = None  # replaced by build_release.py for the pinned companion
ASSETS = {"": ("index.html", "text/html; charset=utf-8"), "board.js": ("board.js", "text/javascript; charset=utf-8"), "board.css": ("board.css", "text/css; charset=utf-8")}
ACTION_LOCK = threading.Lock()
ANDROID_STARTS = {}
BACKGROUND = threading.BoundedSemaphore(6)
PREVIEW_LIMIT_S = 5
PREVIEW_INDEX_TTL = 15
TOOL_ENV = {k: v for k, v in os.environ.items() if k in {"HOME", "USER", "LOGNAME", "TMPDIR", "PATH", "LANG", "LC_ALL", "DEVELOPER_DIR"}}
TOOL_ENV.update({"ADB_SERVER_SOCKET": "tcp:127.0.0.1:5037", "ANDROID_SDK_ROOT": str(SDK)})


def run(args, timeout=6, max_bytes=20_000_000):
    """Bound execution time, memory, and independent stderr; never run through a shell."""
    with subprocess.Popen(args, env=TOOL_ENV, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        out = queue.Queue(1)

        def read():
            try:
                out.put(process.stdout.read(max_bytes + 1))
            except OSError:
                out.put(b"")

        thread = threading.Thread(target=read, daemon=True)
        thread.start()
        try:
            data = out.get(timeout=timeout)
            if len(data) > max_bytes or process.wait(timeout=1):
                raise OSError("Device command failed")
            return data
        except (queue.Empty, subprocess.TimeoutExpired):
            raise OSError("Device command timed out")
        finally:
            if process.poll() is None:
                process.kill()


def dimensions(profile):
    if isinstance(profile, dict):
        if profile.get("displayType") == "integrated":
            w, h, scale = (profile.get(k) for k in ("width", "height", "scale"))
            if all(type(n) is int and 0 < n < 10000 for n in (w, h)) and type(scale) in (int, float) and 0 < scale <= 8:
                return f"{w / scale:g} × {h / scale:g} pt · {w} × {h} px"
        children = profile.values()
    elif isinstance(profile, list):
        children = profile
    else:
        return ""
    return next((size for child in children if (size := dimensions(child))), "")


def available_ios_sizes(execute=run):
    try:
        types = json.loads(execute([XCRUN, "simctl", "list", "devicetypes", "-j"]))["devicetypes"]
    except (OSError, ValueError, KeyError):
        return {}
    result = {}
    for record in types:
        try:
            bundle = Path(record["bundlePath"]).resolve(strict=True)
            root = str(bundle)
            if not (root.startswith("/Applications/") or root.startswith("/Library/Developer/CoreSimulator/")):
                continue
            path = bundle / "Contents/Resources/capabilities.plist"
            if path.stat().st_size <= 2_000_000:
                with path.open("rb") as data:
                    result[record["identifier"]] = dimensions(plistlib.load(data))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result


def local_adb_running():
    try:
        with socket.create_connection(("127.0.0.1", 5037), timeout=0.2):
            return True
    except OSError:
        return False


def get_devices(execute=run, adb_running=local_adb_running, ios_sizes=available_ios_sizes):
    devices, unavailable = {}, []
    try:
        result = json.loads(execute([XCRUN, "simctl", "list", "devices", "available", "-j"]))
        sizes = ios_sizes(execute)
        for runtime, records in result["devices"].items():
            if not runtime.startswith("com.apple.CoreSimulator.SimRuntime.iOS-"):
                continue
            for item in records:
                udid = item.get("udid", "")
                if not UUID.fullmatch(udid) or item.get("isAvailable") is not True:
                    continue
                key = "ios:" + udid
                devices[key] = dict(id=key, platform="ios", name=item["name"], os=runtime.split(".iOS-")[-1].replace("-", "."),
                                    state=item["state"], target=udid, serial=None, dimensions=sizes.get(item.get("deviceTypeIdentifier"), ""))
    except (OSError, ValueError, KeyError, TypeError):
        unavailable.append("iOS 도구를 사용할 수 없어요.")
    try:
        avds = {line for line in execute([EMULATOR, "-list-avds"]).decode().splitlines() if AVD.fullmatch(line)}
        lines = execute([ADB, "devices"]).decode().splitlines() if adb_running() else []
        for line in lines:
            fields = line.split()
            if len(fields) != 2 or not SERIAL.fullmatch(fields[0]) or fields[1] != "device":
                continue
            serial = fields[0]
            try:
                answer = execute([ADB, "-s", serial, "emu", "avd", "name"], timeout=2).decode().splitlines()
            except (OSError, ValueError):
                continue
            if len(answer) < 2 or answer[-1] != "OK" or answer[0] not in avds:
                continue
            name = answer[0]
            avds.remove(name)
            key = "android:" + name
            devices[key] = dict(id=key, platform="android", name=name, os="", state="Booted", target=name, serial=serial)
        for name in sorted(avds):
            key = "android:" + name
            devices[key] = dict(id=key, platform="android", name=name, os="", state="Shutdown", target=name, serial=None)
    except (OSError, ValueError):
        unavailable.append("Android SDK 도구를 사용할 수 없어요.")
    return devices, unavailable


def perform(device, action, execute=run):
    ios, target, serial = device["platform"] == "ios", device["target"], device["serial"]
    if ios and not UUID.fullmatch(target) or not ios and not AVD.fullmatch(target):
        raise ValueError("목록에 등록된 기기가 아니에요.")
    if not ios and action != "boot" and not SERIAL.fullmatch(serial or ""):
        raise ValueError("Android 에뮬레이터만 지원해요.")
    if action == "boot":
        if device["state"] != "Shutdown":
            raise ValueError("꺼진 상태의 기기만 시작할 수 있어요.")
        if ios:
            execute([XCRUN, "simctl", "boot", target], timeout=25)
        else:
            now = time.monotonic()
            if ANDROID_STARTS.get(target, 0) > now:
                raise ValueError("이미 시작 요청했어요. 잠시 후 다시 확인해 주세요.")
            subprocess.Popen([EMULATOR, "-avd", target], env=TOOL_ENV, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            ANDROID_STARTS[target] = now + 120
        return
    if device["state"] != "Booted":
        raise ValueError("먼저 기기를 시작해 주세요.")
    if action in {"dark", "light"}:
        args = ([XCRUN, "simctl", "ui", target, "appearance", action] if ios else
                [ADB, "-s", serial, "shell", "cmd", "uimode", "night", "yes" if action == "dark" else "no"])
        execute(args)
    elif not ios and action in PRESETS:
        execute([ADB, "-s", serial, "shell", "wm", "size", PRESETS[action]])
    else:
        raise ValueError("이 기기에서 실행할 수 없는 동작이에요.")


def capture(device, execute=run):
    def bounded(args):
        return execute(args, timeout=PREVIEW_LIMIT_S)
    if device["state"] != "Booted":
        raise ValueError("실행 중인 기기만 미리 볼 수 있어요.")
    if device["platform"] == "ios" and UUID.fullmatch(device["target"]):
        # Xcode 27.2 advertises "-" for stdout but writes a file named "-" instead.
        # Private short-lived scratch file; never store a screenshot in the repo.
        with tempfile.TemporaryDirectory(prefix="lazyest-sim-shot-") as directory:
            path = Path(directory) / "preview.png"
            bounded([XCRUN, "simctl", "io", device["target"], "screenshot", "--type=png", str(path)])
            with path.open("rb") as image:
                data = image.read(20_000_001)
    elif device["platform"] == "android" and SERIAL.fullmatch(device["serial"] or ""):
        data = bounded([ADB, "-s", device["serial"], "exec-out", "screencap", "-p"])
    else:
        raise ValueError("목록에 등록된 기기가 아니에요.")
    if len(data) > 20_000_000:
        raise OSError("Preview exceeds limit")
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise OSError("Invalid preview")
    return data


def confirm_preview_identity(device, execute=run):
    """Only preview may use cached discovery; Android serial reuse fails closed."""
    if device["platform"] != "android":
        return
    serial = device["serial"] or ""
    if not SERIAL.fullmatch(serial) or not local_adb_running():
        raise ValueError("실행 중인 Android 에뮬레이터만 미리 볼 수 있어요.")
    rows = execute([ADB, "-s", serial, "emu", "avd", "name"], timeout=2, max_bytes=1024).decode().splitlines()
    if rows != [device["target"], "OK"]:
        raise ValueError("기기 목록을 새로고침해 주세요.")


class BoardServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, port, capability, inventory=get_devices, preview=capture, identify=confirm_preview_identity):
        super().__init__(("127.0.0.1", port), Handler)
        self.origin = "http://127.0.0.1:" + str(self.server_port)
        self.prefix = "/panel/" + capability + "/"
        self.inventory = inventory
        self.preview = preview
        self.identify = identify
        self.preview_lock = threading.Lock()
        self.closing = threading.Event()
        self.inventory_lock = threading.Lock()
        self.cached_index = {}
        self.index_time = 0.0

    def read_inventory(self, force):
        with self.inventory_lock:
            if not force and time.monotonic() - self.index_time < PREVIEW_INDEX_TTL:
                return self.cached_index, []
            devices, warnings = self.inventory()
            self.cached_index = devices
            self.index_time = time.monotonic()
            return devices, warnings


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, *_):
        # Request paths contain the pairing capability.
        return

    def send(self, status, mime, data):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'none'; connect-src 'self'; img-src 'self' blob:; script-src 'self'; style-src 'self'; frame-src 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def json(self, status, payload):
        self.send(status, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False).encode())

    def route(self):
        if self.headers.get_all("Host") != [self.server.origin.removeprefix("http://")]:
            return None
        site = self.headers.get_all("Sec-Fetch-Site") or []
        if site and (len(site) != 1 or site[0] not in {"same-origin", "none"}):
            return None
        origin = self.headers.get_all("Origin") or []
        if origin and origin != [self.server.origin]:
            return None
        prefix = self.server.prefix
        if len(self.path) < len(prefix) or not hmac.compare_digest(self.path[:len(prefix)].encode(), prefix.encode()):
            return None
        return self.path[len(prefix):]

    def do_GET(self):
        route = self.route()
        if route in ASSETS:
            name, mime = ASSETS[route]
            data = EMBEDDED_ASSETS[name] if EMBEDDED_ASSETS is not None else (BASE / "web" / name).read_bytes()
            self.send(200, mime, data)
        else:
            self.json(404, {"error": "찾을 수 없어요."})

    def do_POST(self):
        route = self.route()
        if (route not in {"api/devices", "api/action", "api/preview"}
                or self.headers.get_all("Origin") != [self.server.origin]
                or self.headers.get_all("Content-Type") != ["application/json"]
                or self.headers.get_all("X-Simulator-Board") != ["1"]
                or self.headers.get_all("Transfer-Encoding")):
            self.json(403, {"error": "요청을 허용하지 않아요."})
            return
        length = self.headers.get_all("Content-Length") or []
        if len(length) != 1 or not re.fullmatch(r"[0-9]{1,4}", length[0]) or not 0 < int(length[0]) <= 2048:
            self.json(400, {"error": "요청 형식을 확인해 주세요."})
            return
        try:
            body = json.loads(self.rfile.read(int(length[0])))
            keys = {"api/devices": set(), "api/action": {"id", "action"}, "api/preview": {"id"}}[route]
            if not isinstance(body, dict) or set(body) != keys or any(not isinstance(v, str) for v in body.values()):
                raise ValueError("요청 형식을 확인해 주세요.")
            if route == "api/action" and body["action"] not in {*PRESETS, "light", "dark", "boot", "all-light", "all-dark"}:
                raise ValueError("지원하지 않는 동작이에요.")
            if not BACKGROUND.acquire(blocking=False):
                self.json(429, {"error": "다른 작업이 진행 중이에요."})
                return
            try:
                self.process_route(route, body)
            finally:
                BACKGROUND.release()
        except (UnicodeError, json.JSONDecodeError):
            self.json(400, {"error": "요청 형식을 확인해 주세요."})
        except ValueError as error:
            self.json(400, {"error": str(error)})
        except (OSError, subprocess.SubprocessError):
            self.json(503, {"error": "기기 도구가 응답하지 않아요."})

    def process_route(self, route, body):
        if self.server.closing.is_set():
            self.json(503, {"error": "보드를 닫고 있어요."})
            return
        if route == "api/devices":
            devices, unavailable = self.server.read_inventory(force=True)
            rows = [{k: v for k, v in device.items() if k not in {"target", "serial"}} for device in devices.values()]
            self.json(200, {"devices": rows, "warnings": unavailable})
            return
        if route == "api/preview":
            if not self.server.preview_lock.acquire(blocking=False):
                self.json(429, {"error": "다른 화면을 가져오고 있어요."})
                return
            try:
                devices, _ = self.server.read_inventory(force=False)
                if body["id"] not in devices:
                    raise ValueError("목록에 등록된 기기가 아니에요.")
                device = devices[body["id"]]
                self.server.identify(device)
                self.send(200, "image/png", self.server.preview(device))
            finally:
                self.server.preview_lock.release()
            return
        with ACTION_LOCK:
            devices, _ = self.server.read_inventory(force=True)
            action = body["action"]
            if action not in {"all-light", "all-dark"}:
                if body["id"] not in devices:
                    raise ValueError("목록에 등록된 기기가 아니에요.")
                perform(devices[body["id"]], action)
                self.json(200, {"changed": 1, "failed": 0})
                return
            if body["id"] != "":
                raise ValueError("요청 형식을 확인해 주세요.")
            changed = failed = 0
            for device in devices.values():
                if device["state"] != "Booted":
                    continue
                try:
                    perform(device, action[4:])
                    changed += 1
                except (OSError, ValueError, subprocess.SubprocessError):
                    failed += 1
            self.json(200, {"changed": changed, "failed": failed})


def local_capability():
    directory = Path.home() / ".config/lazyest-simulator-board"
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise SystemExit("Pairing directory must be private and owned by this account.")
    path = directory / "pairing"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as writer:
            writer.write(secrets.token_hex(32) + "\n")
    except FileExistsError:
        pass
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as reader:
        info = os.fstat(reader.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise SystemExit("Pairing file must be a private regular file owned by this account.")
        key = reader.read(65).strip()
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        raise SystemExit("Invalid local pairing file.")
    return key


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--stdio-lifecycle", action="store_true",
                        help="Run only until the launching host closes its stdin pipe.")
    options = parser.parse_args()
    if options.stdio_lifecycle:
        if os.isatty(sys.stdin.fileno()) or not stat.S_ISFIFO(os.fstat(sys.stdin.fileno()).st_mode):
            parser.error("--stdio-lifecycle requires an owner process's stdin pipe")
        port = 0 if options.port is None else options.port
        capability = secrets.token_hex(32)
    else:
        port = 8779 if options.port is None else options.port
        capability = None
    if not (options.stdio_lifecycle and port == 0) and not 1024 <= port <= 65535:
        parser.error("port must be between 1024 and 65535")
    with BoardServer(port, capability or local_capability()) as server:
        endpoint = server.origin + server.prefix
        if options.stdio_lifecycle:
            # The hold-open pipe carries no commands. EOF is the only lifecycle signal.
            def watch_parent():
                try:
                    while os.read(sys.stdin.fileno(), 1024):
                        pass
                except OSError:
                    pass
                server.closing.set()
                server.shutdown()
                # Give the sole active capture its bounded command timeout and
                # private temporary-directory cleanup before process exit.
                if server.preview_lock.acquire(timeout=PREVIEW_LIMIT_S + 1):
                    server.preview_lock.release()
            parent_monitor = threading.Thread(target=watch_parent, daemon=True)
            parent_monitor.start()
            print(json.dumps({"endpoint": endpoint}, separators=(",", ":")), flush=True)
        else:
            print("Local pairing URL (keep private):\n" + endpoint, flush=True)
        try:
            server.serve_forever(poll_interval=0.2)
            if options.stdio_lifecycle:
                parent_monitor.join()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
