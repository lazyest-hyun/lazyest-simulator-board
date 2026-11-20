"""Build a deterministic, standalone companion plus its Lazyest manifest."""
import argparse
import hashlib
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
MARKER = b"EMBEDDED_ASSETS = None  # replaced by build_release.py for the pinned companion"
FILES = ("index.html", "board.js", "board.css")
RELEASE_VERSION = "1.0.0"


def bundle(output):
    index = {name: (BASE / "web" / name).read_bytes() for name in FILES}
    source = (BASE / "simulator_board.py").read_bytes()
    if source.count(MARKER) != 1:
        raise ValueError("Missing single embedded-assets marker")
    source = source.replace(MARKER, b"EMBEDDED_ASSETS = " + repr(index).encode("ascii"))
    manifest = json.loads((BASE / "plugin.json").read_text())
    manifest["managedSHA256"] = hashlib.sha256(source).hexdigest()
    output.mkdir(parents=True, exist_ok=True)
    (output / "simulator-board.py").write_bytes(source)
    screen = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode("utf-8")
    (output / "screen-v1.json").write_bytes(screen)
    release = {
        "schemaVersion": 1, "pluginID": manifest["pluginID"], "version": RELEASE_VERSION,
        "hostAPI": 1, "screen": {
            "name": "screen-v1.json", "bytes": len(screen),
            "sha256": hashlib.sha256(screen).hexdigest(),
        },
    }
    (output / "release-v1.json").write_bytes((json.dumps(release, sort_keys=True, indent=2) + "\n").encode("utf-8"))
    return manifest


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--output", type=Path, default=BASE / "dist")
    args = cli.parse_args()
    print("Built pinned local companion:", bundle(args.output)["managedSHA256"])
