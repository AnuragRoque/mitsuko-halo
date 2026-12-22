# MITSUKO Halo

Replacement for Ambit for the CH340 "AStrip" (80 LEDs) around the Alienware monitor. It includes
everything Ambit had: all 98 Ambit scenes in their 8 categories, the 42 colour cards and the 6 music presets.
On top of that: 100 updates/s screen sync, a full editor, per-LED painting, and an AI that can design scenes.

## Run
- Double-click `run.pyw` to open the **Halo Studio** window. Closing the window keeps Halo running in the tray.
- **Tray icon** (shows the live LED colour): left-click opens Studio. Right-click gives power, modes, Scenes ▸ category,
  Custom, brightness and response.
- **Ctrl+Alt+L** opens the quick search bar anywhere. Type, then Enter. Shift+Enter asks the AI.
- *Start with Windows* (Settings page or tray) starts Halo quietly in the tray.
- Halo closes Ambit automatically when it starts, because only one app can use COM11.

## Smart features
- **Auto Movie / Gaming.** While you're in screen sync, something going fullscreen on the captured monitor
  switches the lights: a browser or video player goes to Movie, any other app goes to Gaming. Your settings come
  back when you leave fullscreen. You can turn this on or off in the Screen page, Settings or the tray.
- **Movie feel: Ambient or Action.** Action watches the whole picture, not just the edges, for sudden flashes
  (gunfire, explosions). It flashes the strip in that colour, then fades. Brightening is instant and fading stays
  smooth. There is also a *Flash strength* slider. The *Action movie* scene always uses Action.
- **Music.** Brightness follows the loudness and every beat flashes, then drops quickly. **Music video** mode
  mixes the screen's colours with the beat.
- **Performance mode.** A still light at full brightness: Warm, Natural, Cool white, Study, Work, Coding, Relax or
  Night. Screen capture and audio stop and the render loop idles (about 0.3% CPU). Turn it on from Home, the tray
  or by typing `performance mode`. Picking any other scene turns it off.
- **Favourites.** Right-click any scene and choose *Add to favourites*. Favourites show first and get their own
  chip, and they also appear on Home.
- **AI in Create.** *Generate with AI* fills every field from a description without saving, so you can adjust
  first. Custom > *New with AI* does the same.
- **Themes.** Halo Dark (drifting light, ring watermark), Mono, Cinematic / Gaming (neon), and Windows (follows
  the system light/dark mode and accent colour, with optional Mica). Optionally the app is tinted with the strip's
  colour.

## Studio pages
- **Home**: power, brightness, quick scenes, command box.
- **Scenes**: Halo's scenes plus all of Ambit's presets, filtered by category (Sync, Music, Everyday, Nature, Fun, Festival,
  Time, Emotion, Game, Life, Action, World Cup, Colour cards). Click to play. Right-click > *Edit a copy*.
- **Custom**: your scenes and AI-made ones. Each is a file in `%APPDATA%\Halo\custom\`. Right-click to edit,
  duplicate or delete.
- **Create**: make or edit a scene. Pick the colours, the **effect**, an **extra effect** on top, the direction, and the
  sliders: speed, intensity, brightness, **Other LEDs (0 = off)**, tail/width, number of moving lights.
  Choose the effect *Paint LEDs* to click or drag colours onto individual LEDs (Fill side / From colours / Spin).
  Changes show on the strip live. *Save to Custom* stores the scene.
- **Screen**: Soft / Normal / Instant response, saturation, edge depth, movie black bars, monitor.
- **Music**: Halo and Ambit music presets, style (spectrum / pulse / VU meter / random), sensitivity.
- **Settings**: warmth, LED gamma, white balance, AI provider + keys, autostart, hotkey, device info.

## Effects
static, gradient, breathe, wave, flow, symmetry, two sides, rolling, drift, wind, aurora, fire, candle, twinkle,
rainbow, ocean, **comet/chase**, **scanner** (end to end), rebound, shuttle, marquee, open/close, rise, flash,
random pixels, north star, **paint**. Extra effects: breathe, sparkle, flicker, rise, marquee, north star.
**Other LEDs / background = 0** means LEDs that are not part of the moving light are fully off.

## Things you can type (instant, no AI)
`warm` · `study` · `coding` · `movie` · `gaming` · `music` · `pop music` · `forest` · `moonlight` · `thunderstorm` ·
`morning mist` · `diwali` · `fairy lights` · `chase` · `scanner` · `surprise me` · `off` / `on` · `40%` ·
`brighter` · `warmer` · `soft` / `instant` · `red chase` · `blue scanner` · `green comet others off` ·
`others off` · `longer tail` · `reverse` · `3 lights` · `3000k`. Typos and Hinglish colours work too.
Descriptive requests (`rainy night in tokyo`) go to the AI. The scene it designs is saved to Custom.

## AI provider (Settings page, or `%APPDATA%\Halo\config.json` -> `ai`)
`claude_code` (your Claude Pro via the `claude` CLI) · `openai` (+ API key) · `ollama` (offline) · `none`.

## Command line / other apps
`python -m halo warm 40%`. Local API `http://127.0.0.1:47800`: `GET /state`, `POST /command {"text"}`,
`POST /actions {"actions": [...]}`, `POST /open`, `POST /show`, `POST /quit`.

## Files
- `native/capture.cpp` -> `halo/halo_capture.dll`: GPU screen capture on the GPU that drives the monitor.
- `halo/presets/ambit.json`: Ambit's presets converted by `tools/import_ambit.py`. Kept even if Ambit is uninstalled.
- `%APPDATA%\Halo\config.json` holds settings, `custom\*.json` holds your scenes, `halo.log` holds the log.
