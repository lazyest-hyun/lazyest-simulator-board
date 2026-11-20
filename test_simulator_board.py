import http.client
import json
import threading
import subprocess
import socket
import re
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import simulator_board as sb

UDID = "11111111-2222-4333-8444-555555555555"
IOS = {"id":"ios:"+UDID, "platform":"ios", "name":"iPhone", "target":UDID, "serial":None, "state":"Booted"}
ANDROID = {"id":"android:Pixel_8", "platform":"android", "name":"Pixel_8", "target":"Pixel_8", "serial":"emulator-5554", "state":"Booted"}


class DeviceTests(unittest.TestCase):
    def test_ios_inventory_excludes_unavailable_and_other_platforms(self):
        base = {"udid":UDID, "name":"iPhone", "isAvailable":True, "state":"Shutdown", "deviceTypeIdentifier":"known"}
        payload = {"devices":{
            "com.apple.CoreSimulator.SimRuntime.iOS-27-2": [base, {**base,"udid":"invalid"}, {**base,"isAvailable":False}],
            "com.apple.CoreSimulator.SimRuntime.watchOS-27": [base]}}
        fake = Mock(side_effect=[json.dumps(payload).encode(), b""])
        devices, errors = sb.get_devices(fake, lambda:False, lambda _:{"known":"402 × 874 pt"})
        self.assertEqual(list(devices), [IOS["id"]])
        self.assertEqual(devices[IOS["id"]]["dimensions"], "402 × 874 pt")
        self.assertEqual(errors, [])
        self.assertFalse(any(args[0][0] == sb.ADB for args, _ in fake.call_args_list))

    def test_android_inventory_excludes_physical_offline_and_unknown(self):
        fake = Mock(side_effect=[b'{"devices":{}}', b"Pixel_8\nPixel_9\n--bad\n",
                                b"PHYSICAL-123 device\nemulator-5554 device\nemulator-5556 offline\nemulator-5558 device\n",
                                b"Pixel_8\nOK\n", b"Unlisted\nOK\n"])
        devices, _ = sb.get_devices(fake, lambda:True, lambda _: {})
        self.assertEqual(list(devices), ["android:Pixel_8","android:Pixel_9"])
        self.assertEqual(devices["android:Pixel_8"]["state"], "Booted")
        self.assertEqual(devices["android:Pixel_9"]["state"], "Shutdown")
        self.assertFalse(any("PHYSICAL-123" in args[0] for args, _ in fake.call_args_list))

    def test_actions_fixed_arguments(self):
        fake = Mock()
        sb.perform(IOS, "light", fake)
        fake.assert_called_once_with([sb.XCRUN,"simctl","ui",UDID,"appearance","light"])
        fake.reset_mock()
        sb.perform(ANDROID, "dark", fake)
        fake.assert_called_once_with([sb.ADB,"-s","emulator-5554","shell","cmd","uimode","night","yes"])
        for choice, size in sb.PRESETS.items():
            fake.reset_mock()
            sb.perform(ANDROID, choice, fake)
            fake.assert_called_once_with([sb.ADB,"-s","emulator-5554","shell","wm","size",size])

    def test_controls_reject_wrong_platform_and_unknown_target(self):
        fake = Mock()
        for device, action in [(IOS,"tablet"),(IOS,"boot"),(ANDROID,"720x1280;"),({**ANDROID,"serial":"PHYSICAL-123"},"light"),({**IOS,"target":"booted"},"light")]:
            with self.assertRaises(ValueError):
                sb.perform(device, action, fake)
        fake.assert_not_called()

    def test_preview_paths_and_png_validation(self):
        image = b"\x89PNG\r\n\x1a\n" + b"\x00"*4 + b"IHDR" + b"\x00"*8
        def save(args, timeout):
            self.assertEqual(timeout, sb.PREVIEW_LIMIT_S)
            self.assertEqual(args[:-1], [sb.XCRUN,"simctl","io",UDID,"screenshot","--type=png"])
            Path(args[-1]).write_bytes(image)
        self.assertEqual(sb.capture(IOS,save), image)
        fake = Mock(return_value=image)
        self.assertEqual(sb.capture(ANDROID,fake), image)
        fake.assert_called_once_with([sb.ADB,"-s","emulator-5554","exec-out","screencap","-p"], timeout=sb.PREVIEW_LIMIT_S)
        fake.return_value = b"not a screenshot"
        with self.assertRaises(OSError):
            sb.capture(ANDROID,fake)

    def test_cached_android_identity_must_still_match(self):
        for response in (b"Different_AVD\nOK\n", b"Pixel_8\nKO\n"):
            with patch.object(sb, "local_adb_running", return_value=True), self.assertRaises(ValueError):
                sb.confirm_preview_identity(ANDROID, Mock(return_value=response))
        with patch.object(sb, "local_adb_running", return_value=True):
            sb.confirm_preview_identity(ANDROID, Mock(return_value=b"Pixel_8\nOK\n"))

    def test_ios_native_size_is_points_and_pixels(self):
        self.assertEqual(sb.dimensions({"inner":[{"displayType":"integrated","width":1206,"height":2622,"scale":3.0}]}), "402 × 874 pt · 1206 × 2622 px")


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.server = sb.BoardServer(0, "a"*64, lambda:({IOS["id"]:IOS, ANDROID["id"]:ANDROID}, []))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.secure = {"Origin":self.server.origin,"Content-Type":"application/json","X-Simulator-Board":"1"}

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, method, path, body=None, headers=None, prefix=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        conn.request(method, (self.server.prefix if prefix else "")+path,
                     body=None if body is None else json.dumps(body), headers=headers or {})
        response = conn.getresponse()
        out = response.status, dict(response.getheaders()), response.read()
        conn.close()
        return out

    def test_static_requires_exact_host_path_and_same_origin(self):
        status, headers, data = self.request("GET","")
        self.assertEqual(status,200)
        self.assertIn(b"Simulator Board",data)
        self.assertIn("default-src 'none'",headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"],"no-store")
        self.assertNotIn("Access-Control-Allow-Origin",headers)
        for path, headers, prefix in [("/",{},False),("board.js?x",{},True),
            ("",{"Host":"anything.invalid"},True),("",{"Origin":"http://example.invalid"},True),
            ("",{"Sec-Fetch-Site":"same-site"},True),("..",{},True)]:
            self.assertEqual(self.request("GET",path,headers=headers,prefix=prefix)[0],404)

    def test_csrf_and_typed_allowlist(self):
        with patch.object(sb,"perform") as act:
            for extra in [{}, {**self.secure,"Origin":"null"}, {**self.secure,"Sec-Fetch-Site":"cross-site"}, {**self.secure,"Content-Type":"text/plain"}, {**self.secure,"Transfer-Encoding":"chunked"}]:
                self.assertEqual(self.request("POST","api/action",{"id":IOS["id"],"action":"light"},extra)[0],403)
            for data in [{"id":IOS["id"],"action":"command"}, {"id":"PHYSICAL-123","action":"light"},
                         {"id":IOS["id"],"action":"light","shell":"x"}, {"id":IOS["id"],"action":"all-dark"}]:
                self.assertEqual(self.request("POST","api/action",data,self.secure)[0],400)
            act.assert_not_called()
            self.assertEqual(self.request("POST","api/action",{"id":IOS["id"],"action":"light"},self.secure)[0],200)
            act.assert_called_once_with(IOS,"light")

    def test_inventory_removes_internal_arguments(self):
        result=json.loads(self.request("POST","api/devices",{},self.secure)[2])
        self.assertNotIn("serial", result["devices"][0])
        self.assertNotIn("target", result["devices"][0])

    def test_inventory_cache_is_read_only_and_globally_serializes_capture(self):
        entered, unblock = threading.Event(), threading.Event()
        inventory = Mock(return_value=({IOS["id"]:IOS, ANDROID["id"]:ANDROID}, []))
        self.server.inventory = inventory
        def fake_preview(_):
            entered.set()
            if not unblock.wait(2):
                raise OSError("Test timed out")
            return b"fake PNG"
        self.server.preview = fake_preview
        self.server.identify = Mock()
        self.assertEqual(self.request("POST","api/devices",{},self.secure)[0],200)
        results = []
        thread = threading.Thread(target=lambda: results.append(self.request("POST","api/preview",{"id":IOS["id"]},self.secure)[0]))
        thread.start()
        try:
            self.assertTrue(entered.wait(1))
            self.assertEqual(self.request("POST","api/preview",{"id":ANDROID["id"]},self.secure)[0],429)
            self.assertEqual(inventory.call_count,1)
            with patch.object(sb,"perform") as act:
                self.assertEqual(self.request("POST","api/action",{"id":IOS["id"],"action":"light"},self.secure)[0],200)
                act.assert_called_once_with(IOS,"light")
            self.assertEqual(inventory.call_count,2)
        finally:
            unblock.set()
            thread.join(timeout=3)
        self.assertEqual(results,[200])

    def test_manifest_contains_no_endpoint(self):
        manifest=json.loads((sb.BASE/"plugin.json").read_text())
        self.assertEqual(set(manifest),{"schemaVersion","pluginID","screen","profileSchema","fields","actions"})
        self.assertEqual(manifest["pluginID"],"simulator-board")
        self.assertNotIn("127.0.0.1", json.dumps(manifest))


class LifecycleTests(unittest.TestCase):
    def test_parent_pipe_eof_closes_loopback_listener(self):
        with subprocess.Popen(["/usr/bin/python3","-I","-B",str(sb.BASE/"simulator_board.py"),"--stdio-lifecycle","--port","0"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            try:
                line = process.stdout.readline(1024)
                endpoint = json.loads(line)["endpoint"]
                match = re.fullmatch(r"http://127\.0\.0\.1:([0-9]+)/panel/[a-f0-9]{64}/", endpoint)
                self.assertIsNotNone(match)
                port = int(match.group(1))
                with socket.create_connection(("127.0.0.1",port), timeout=2):
                    pass
                process.stdin.close()
                self.assertEqual(process.wait(timeout=3),0)
                with self.assertRaises(OSError):
                    socket.create_connection(("127.0.0.1",port), timeout=.2)
            finally:
                if process.poll() is None:
                    process.kill()


if __name__ == "__main__":
    unittest.main()
