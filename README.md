# Halo

Replacement for Ambit for the CH340 "AStrip" (80 LEDs) around the Alienware monitor.
Smooth screen sync at 100 updates/s, scenes, music sync, and a search bar that understands plain words.

## Run
- Double-click `run.pyw` (no console). A coloured ring appears in the tray, showing the live LED colour.
- **Ctrl+Alt+L** opens the search bar. Type, then press **Enter**. **Shift+Enter** asks the AI. **Esc** closes it.
- Tray menu: power, screen sync, movie, gaming, music, scenes, brightness, response speed, *Start with Windows*.
- Halo closes Ambit automatically when it starts, because only one app can use COM11.

## Things you can type (instant, no AI)
`warm` · `study` · `work` · `coding` · `movie` · `gaming` · `music` · `music pulse` · `forest` · `wind` ·
`moonlight` · `ocean` · `sunset` · `aurora` · `fire` · `candle` · `cyberpunk` · `rainbow` · `party` · `night`
`surprise me` · `off` / `on` · `40%` · `brighter` / `dimmer` · `warmer` / `cooler` · `more vivid`
`soft` / `normal` / `instant` (how fast screen sync reacts) · `red breathe` · `blue and purple wave` · `3000k`
Typos and Hinglish colours work too (`moonligt`, `neela`, `lal breathe`).

Descriptive requests (`rainy night in tokyo`, `cherry blossom evening`) go to the AI. It designs a scene and
**saves it**, so the same words are instant next time.

## AI provider (`%APPDATA%\Halo\config.json` -> `ai`)
- `"provider": "claude_code"`: uses your Claude Pro through the `claude` CLI (default, no key needed).
- `"provider": "openai"` + `"openai_api_key": "sk-..."` (+ `"openai_model"`): ChatGPT API.
- `"provider": "ollama"` + `"ollama_model"`: fully offline (run `ollama serve`).
- `"provider": "none"`: AI off.

## Command line / other apps
`python -m halo warm 40%` sends a command to the running Halo.
Local API on `http://127.0.0.1:47800`: `GET /state`, `POST /command {"text": "..."}`,
`POST /actions {"actions": [...]}`, `POST /show`, `POST /quit`.

## Settings worth knowing (`config.json`)
- `look.smoothing`: soft | normal | instant
- `look.brightness`, `look.saturation`, `look.warmth`, `look.gamma`
- `capture.depth`: how far into the screen each LED looks (0.14)
- `capture.letterbox`: ignore movie black bars
- `device.fps`: updates per second sent to the strip (100)
- `hotkey`: e.g. `"ctrl+alt+l"`

## How it works
- `native/capture.cpp` -> `halo_capture.dll`: DXGI desktop duplication on the GPU that drives the monitor,
  shrunk to 160x90 on the GPU with linear-light mipmaps. Uses almost no CPU.
- `screen.py`: per-LED edge sampling with soft overlap, plus black-bar detection.
- `engine.py`: 100 Hz loop with adaptive smoothing. Small changes glide and scene cuts snap instantly.
- `device.py`: strip protocol: `AA 55 01 00 F1 00 + 80xRGB + 0D 0A` at 460800 baud.
- `effects.py` / `scenes.py`: scenes are JSON (palette + motion), which is why the AI can create them.
- Logs: `%APPDATA%\Halo\halo.log`
