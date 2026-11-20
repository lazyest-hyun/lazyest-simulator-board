# Lazyest Simulator Board

A local Mac companion with a configurable grid for iOS Simulator and Android Emulator. It does not manage phones, remote devices, source code, or arbitrary commands.

## Run on the development Mac

- Requires macOS and Python 3.9+. Xcode with installed iOS runtimes enables iOS. Android uses the SDK at `~/Library/Android/sdk` and already-configured AVDs. The board does not install SDKs, start ADB for passive inspection, or start devices automatically.
- From this folder, run `python3 simulator_board.py` (or use `--port 8779`, the default).
- Open the private pairing URL printed by that terminal. For a compatible Lazyest host, explicitly pair that exact URL to the verified Simulator Board plugin. Keep the entire path private. Even within a shared office, it is local to this Mac and will not work from another computer.
- The release manifest `plugin.json` is separate from the companion. It contains no URL, cannot automatically launch the companion, and does not grant device control by itself. Building this source does not publish a release.

Choose 1–4 columns (the layout stacks on narrow windows), use arrows to change card order, and select only the devices you want to preview. Click **화면 갱신** for individual screenshots; optional automatic updates take turns among selected devices only poll visible previews and stop in hidden tabs. Open as many previews as you like; only the latest eight screenshots live in memory and older offscreen screenshots are dropped first. Previews are read-only, not remote input or video streaming. Appearance controls change the chosen running simulator or emulator, or all running devices if explicitly requested. Android has fixed logical display-size presets and a reset to its device default; they do not change density or reconfigure the AVD.

iOS cards show native points and pixels when Xcode supplies the device profile. Change models for different hardware sizes. In Xcode 27 Device Hub, if **Enter resize mode** is offered for your window, use that UI. The board does not expose CLI screen geometry changes. Xcode can manage compatible screen modes, but that is different from resizing an ordinary device window.

## Local boundary

The server listens exclusively on `127.0.0.1`, restricts the HTTP Host and Origin, requires the capability-specific path and typed same-origin JSON requests, and denies redirects, framing, external assets and cross-origin resource loads. Device commands accept enumerated iOS UDIDs or locally configured, ADB-verified emulator identities only. The app sends no requests off-machine and keeps no screenshots after each request (Xcode 27.2 capture uses a private temporary file). Pair only locally; never copy or publish the pairing link. On first explicit launch its capability is generated under a private local config directory. To revoke it, stop the companion and remove only `~/.config/lazyest-simulator-board/pairing`, then launch and pair again.

## Packaged companion and parent lifecycle

`python3 build_release.py` builds `dist/simulator-board.py` (web assets embedded), `dist/screen-v1.json` (pins the companion SHA-256), and `dist/release-v1.json` (pins the screen descriptor). This makes local files, not a GitHub release; release pins and independent owner approval belong to the host. The host must verify the exact approved digest and execute a private verified copy, never a mutable adjacent source checkout. It invokes `/usr/bin/python3 -I -B <approved-companion> --stdio-lifecycle --port 0` with an open parent-owned stdin pipe. The process serves on an ephemeral port and emits one JSON line with an `endpoint` for the private web view. Treat this endpoint as a secret; do not persist, print, or log it. Closing the parent pipe stops the process. No command is read from stdin. No daemon or persisted pair is created by this mode.

## Tests

`python3 -m unittest -v` runs fixtures for device enumeration, typed actions, previews, and rejection of unpaired or cross-origin requests. Fixture tests never start or modify devices. The macOS JavaScriptCore shell can run `test_preview.js` to verify the browser queue, rapid close/reopen and hidden-panel cleanup.
