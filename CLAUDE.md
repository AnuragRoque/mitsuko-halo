# MITSUKO Halo - project memory

Windows app that replaces **Ambit** (Zhongyuan Innovation, Flutter) for the user's **CH340 "AStrip 5"**
80-LED strip around the Alienware monitor. The box says Halo / MITSUKO, so the display name is "MITSUKO Halo"
(still waiting for the user to confirm the order). The Python package is `halo`.

## Run / restart / inspect
- Start: `pythonw run.pyw` (opens the Studio window). `run.pyw --tray` starts in the tray only (used by autostart).
  Start Menu shortcut: `%APPDATA%\Microsoft\Windows\Start Menu\Programs\MITSUKO Halo.lnk`.
- Restart after code changes: `POST http://127.0.0.1:47800/quit`, wait 2 s, then
  `Start-Process C:\Python312\pythonw.exe '"...\halo\run.pyw"' -WorkingDirectory ...\halo`.
- Local API (127.0.0.1:47800): `GET /state`, `POST /command {"text","ai"}`, `POST /actions {"actions":[...]}`,
  `/open` (Studio), `/show` (search bar), `/quit`,
  `/snapshot {"page": "Home|Scenes|Custom|Create|Screen|Music|Settings|theme:<id>", "path": "...png"}`.
  `/snapshot` renders Halo's own window to a PNG. **Use it to check the UI. Don't screenshot the user's screen.**
- Files: config `%APPDATA%\Halo\config.json`, custom scenes `%APPDATA%\Halo\custom\*.json` (one per scene),
  log `%APPDATA%\Halo\halo.log`, icon cache `%APPDATA%\Halo\cache\`.
- Halo kills Ambit on start (`close_ambit`), because only one process can open COM11.
- Hotkey Ctrl+Alt+L opens the quick search bar. The tray icon colour follows the LEDs. Left-click opens Studio.

## Strip protocol (confirmed; matches the user's docs in reverse_docs_engineering_of_ambit/)
- CH340 VID 1A86 PID 7523 (COM11), **460800 8N1**. Packet: `AA 55 | cmd | len(BE, 2 bytes) | payload | 0D 0A`, no checksum.
- `cmd 00` len 0 = hello. The reply is cmd 00 with 13 bytes: `40 29 00 01 2D 23 19 01 | 0D 0D 0E 1A 0E`
  (bytes 8..12 = [bottomA 13, bottomB 13, left 14, top 26, right 14]).
- `cmd 01` len 241 = frame: `00` + 80 x RGB. `cmd 02` from the device = status/heartbeat (ignored).
- The strip holds the last frame forever. Power off = a black frame. Ambit only sends about 16 fps; Halo sends up to 100.
- **Layout:** LED 0 is the bottom of the left side, going clockwise: left 14 (0-13), top 26 (14-39), right 14 (40-53),
  bottom 26 (54-79). Read automatically from the info bytes (`device.layout_segments`). An earlier
  13/26/13/28 map was wrong; the engine migrates it.

## Bluetooth room lamp (`lamp.py`, added 2026-12-17)
- Second light: LEDDMX-03-315D (AC:C2:01:A5:31:5D), the "LED LAMP" Android app's BLE lamp. Its protocol comes from the
  APK and is described in `...\04 PROJECT MAIN\20 Smart Home\10 Led Lamp bt\README.md`. Service FFE0 / char FFE1, 9-byte packets
  `7B FF 04 01|00 FF FF FF FF BF` on/off, `7B FF 07 R G B FF FF BF` colour, `7B FF 01 p*32/100 p 00 FF FF BF` brightness.
- `BleLamp` runs bleak on its own asyncio thread. `engine._run` calls `lamp.push(out, power, layout)` every frame.
  The frame becomes one colour (`frame_colour`: bright, saturated LEDs weigh more; level = mean LED level), sent on
  change at up to `max_hz` (20). The lamp's own brightness is pinned to 100% and Halo's look is already in the colour.
  Halo off → it follows the fade, then sends the off command.
- Config `lamp: {enabled, zone (all|top|left|right|bottom), name_prefix, address, max_hz}`. Actions `{"lamp": bool}`,
  `{"lamp_zone": ...}`. `/state` has `lamp: {enabled, status, note, name, zone, rgb}`. Settings has a "Bluetooth room
  lamp" card. Needs `pip install bleak` (installed in C:\Python312).
- Only one connection at a time: a connected lamp stops advertising, so Halo can't find it while the phone app,
  the web page or `LED Lamp.exe` is connected. bleak can't connect by address without seeing an advertisement.
- `/snapshot` page `"Settings@bottom"` scrolls the page to the end before grabbing.
- Power off ends on true black: when the fade goes to sleep the engine sets `cur` to 0. Before this, gamma left the
  strip at about rgb(5,3,2), and the lamp never got its off command. Tested 2026-12-17: colours match the strip exactly.

## Architecture (halo/)
- `native/capture.cpp` builds to `halo/halo_capture.dll` (`native/build.cmd`, TDM-GCC). DXGI DuplicateOutput1 on the
  **adapter that owns the monitor**, shrunk to about 160x90 on the GPU with linear-light mips, then a tiny readback.
- `capture.py`: DLL wrapper thread. `list_monitors()` / `resolve_monitor()` pick monitors by device name **and** friendly
  name, and fall back to primary. (Bug fixed: Qt `QScreen.name()` returns the model "AW2726DL", not `\\.\DISPLAY5`.)
- `screen.py`: sparse per-LED edge weights, black-bar detection and fixed crops (auto/21:9/4:3/16:9/off).
  **Action** style finds whole-frame brightness spikes and flashes in the brightest region's colour.
  **music_react** pumps and flashes the screen colours with the beat (Music video).
- `engine.py`: 100 Hz loop, adaptive smoothing (soft/normal/instant). In Action style brightening is instant.
  Static scenes and Performance mode idle. Sends only on change plus a 5 s keepalive.
  `apply(actions)` is the single entry point for everything (UI, search, API, AI). Also: `set_performance`,
  `corner_test`, `set_capture_monitor`.
- `effects.py`: `SceneMode`, data-driven scenes. 27 motions (comet, scanner, rebound, shuttle, marquee, paint ...),
  overlays, and params palette/speed/intensity/brightness/**background (0 = other LEDs off)**/tail/count/
  direction(cw|ccw|mirror)/accent/leds/rotate.
- `scenes.py`: library keys `forest`, `ambit:<name>`, `card:<name>`, `music:<name>`, `custom:<slug>`.
  `find()` prefers custom > halo > ambit. `presets/ambit.json` (98 scenes, 42 colour cards, 6 music presets) comes from
  `tools/import_ambit.py`.
- `music.py`: WASAPI loopback FFT, spectral-flux beats, styles spectrum/pulse/vu/random, beat pump and flash.
- `automode.py`: fullscreen watcher. A browser or video app goes to Movie, other apps go to Gaming. It only acts from
  plain screen sync and restores the previous look afterwards.
- `commands.py`: instant parser + suggestions (typos, Hinglish colours, "others off", "red chase", "performance mode"...).
  `is_creative()` sends descriptive text to the AI.
- `ai.py`: providers `claude_code` (`claude -p --output-format json --model haiku`, cwd `%APPDATA%\Halo\ai-workdir`),
  `openai`, `ollama`. `ask()` returns actions. `generate_scene()` returns a full editor scene (never auto-saved).
- UI: `theme.py` (tokens, stylesheet, 4 themes halo/mono/neon/windows, optional Mica), `widgets.py` (FxButton with hover
  and press animations and a glow when checked, Group = exclusive buttons synced to the engine, Stepper, Card,
  ThemeCard, RootBackground animated blobs), `icons.py` (Lucide 0.460.0 SVGs in `assets/lucide`, ISC), `studio.py`
  (pages), `ui.py` (tray, search bar, run_ui), `hotkey.py` (RegisterHotKey), `server.py` (API).
- App icon: `tools/make_icon.py` writes `assets/halo.ico` and `halo.png`. AppUserModelID is `Mitsuko.Halo`, so the
  taskbar shows the Halo icon.

## Testing approach
- Headless: `python -I` with `sys.path.insert(0, ".../halo")`. Render every motion/overlay/scene with
  `warnings` as errors. Feed synthetic frames to `ScreenMode._on_frame`.
- The live app runs through the API. CPU measured: about 0.6% for screen sync with the window hidden, 2-3% with Studio
  open, 0.3% in Performance mode.
- Gotchas: Bash heredocs mangle backslashes in Windows paths (use chr(92) or PowerShell). Frida 17 uses
  `Process.getModuleByName(...).getExportByName`. Scripts can't bring windows to the front (foreground lock).

## Status (2026-11-04)
Done: protocol, capture, engine, 27 effects, all Ambit presets imported, Custom folder, Studio with 7 pages, themes,
Lucide icons, favourites, Generate with AI, auto Movie/Gaming, Action movie, Music video, Performance mode,
monitor-selection fix, auto LED layout, corner check, MITSUKO name and icon, Start Menu shortcut.

Not verified yet (needs the user): Action flash strength in real films, auto-switching with real fullscreen,
the taskbar icon, Mica (off by default, "experimental" toggle), hover/press animations.

## Open questions / next ideas
1. Name order: "MITSUKO Halo" or "Halo - MITSUKO"?
2. Windows Dynamic Lighting: the strip can't appear in Windows Settings (that needs a signed virtual HID LampArray
   driver). Possible instead: the strip follows Windows (read `HKCU\Software\Microsoft\Lighting`: Color, EffectType,
   Brightness, Speed, UseSystemAccentColor) and/or the mouse follows Halo (WinRT `Windows.Devices.Lights.LampArray`
   through the installed `winsdk`, may need Halo in the foreground). Waiting for the user to choose.
3. Ambit's key-reactive game lighting (`gameKeyConfig.json`: Keyboard/MOBA/FPS profiles) is not built yet.
4. User's own scenes: "Diwali Wave" (renamed from their first Diwali), "Diwali Glow" (background set to 0),
   "Neon Photos".
