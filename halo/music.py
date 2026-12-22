"""Music sync: analyse whatever is playing (WASAPI loopback) and light the strip."""
import logging
import threading
import time
import warnings

import numpy as np

from .colorutil import hex_to_rgb, hsv_to_rgb, srgb_to_linear

log = logging.getLogger("halo.music")

RATE, BLOCK, NB = 48000, 1024, 24


class AudioAnalyzer:
    def __init__(self):
        self.bands = np.zeros(NB, np.float32)      # 0..1 per band (bass -> treble)
        self.range_db = 42.0                       # smaller = more sensitive
        self.level = 0.0
        self.beat = 0.0
        self.alive = False
        self._stop = threading.Event()
        self._thread = None
        freqs = np.fft.rfftfreq(BLOCK, 1 / RATE)
        edges = np.geomspace(35, 16000, NB + 1)
        self._bin_band = np.digitize(freqs, edges) - 1          # -1 / NB = outside
        self._valid = (self._bin_band >= 0) & (self._bin_band < NB)
        self._counts = np.maximum(1, np.bincount(self._bin_band[self._valid], minlength=NB))
        self._window = np.hanning(BLOCK).astype(np.float32)
        self._peak = np.full(NB, -60.0, np.float32)
        self._smooth = np.zeros(NB, np.float32)
        self._bass_avg = 0.0
        self._last_beat = 0.0
        self._prev_low = np.zeros(8, np.float32)
        self._flux_hist = []

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="halo-audio", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self._thread = None
        self.alive = False

    def _run(self):
        warnings.filterwarnings("ignore")
        import soundcard as sc
        while not self._stop.is_set():
            try:
                spk = sc.default_speaker()
                mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
                log.info("music: listening to %s", spk.name)
                with mic.recorder(samplerate=RATE, channels=2, blocksize=BLOCK) as rec:
                    self.alive = True
                    check = time.monotonic()
                    while not self._stop.is_set():
                        data = rec.record(numframes=BLOCK)
                        self._process(data.mean(axis=1) if data.ndim > 1 else data)
                        if time.monotonic() - check > 3:
                            check = time.monotonic()
                            if sc.default_speaker().name != spk.name:
                                break                                  # output device changed
            except Exception as e:
                self.alive = False
                log.warning("music capture error: %s", e)
                self._stop.wait(2.0)

    def _process(self, x):
        if x.shape[0] < BLOCK:
            x = np.pad(x, (0, BLOCK - x.shape[0]))
        mag = np.abs(np.fft.rfft(x[:BLOCK] * self._window))
        e = np.bincount(self._bin_band[self._valid], weights=mag[self._valid], minlength=NB) / self._counts
        db = 20 * np.log10(e + 1e-9)
        self._peak = np.maximum(db, self._peak - 0.06)                 # slow automatic gain
        rng = self.range_db
        norm = np.clip((db - (self._peak - rng)) / rng, 0, 1)
        if self._peak.max() < -75:                                     # silence
            norm[:] = 0
        up = norm > self._smooth
        self._smooth = np.where(up, self._smooth + (norm - self._smooth) * 0.65,
                                self._smooth + (norm - self._smooth) * 0.12)
        self.bands = self._smooth.astype(np.float32)
        bass = float(self._smooth[:5].mean())
        self.level = float(self._smooth.mean())
        self._bass_avg = 0.96 * self._bass_avg + 0.04 * bass
        # onset detection: spectral flux of the low bands against its recent history
        low = norm[:8]
        flux = float(np.maximum(0.0, low - self._prev_low).sum())
        self._prev_low = low
        self._flux_hist.append(flux)
        if len(self._flux_hist) > 43:                                    # ~1 s of history
            self._flux_hist.pop(0)
        h = np.asarray(self._flux_hist)
        now = time.monotonic()
        if (flux > h.mean() + 1.4 * h.std() and flux > 0.25 and bass > 0.25 and now - self._last_beat > 0.12) or \
                (bass > self._bass_avg * 1.35 + 0.05 and bass > 0.4 and now - self._last_beat > 0.18):
            self._last_beat = now
            self.beat = 1.0


MUSIC_STYLES = {
    "spectrum": "Spectrum: bass at the bottom middle, treble at the top",
    "pulse": "Pulse: the whole strip pulses with the beat",
    "vu": "VU meter: level fills up both sides from the bottom",
    "random": "Random: beats light random LEDs",
}
DEFAULT_MUSIC_PALETTE = ["#ff0055", "#ff6a00", "#ffd000", "#00e0ff", "#7a5cff"]


class MusicMode:
    smooth = False

    def __init__(self, layout, analyzer, style="spectrum", palette=None, breathe=False):
        self.layout = layout
        self.an = analyzer
        self.style = style if style in MUSIC_STYLES else "spectrum"
        self.custom_palette = bool(palette)
        pal = palette or DEFAULT_MUSIC_PALETTE
        self._pal = srgb_to_linear(np.array([hex_to_rgb(c) for c in pal], np.float32))
        self.breathe = breathe
        self._hue = 0.0
        self._peak = 0.0
        self._rcol = np.zeros((layout.n, 3), np.float32)
        self._rlvl = np.zeros(layout.n, np.float32)
        self._rng = np.random.default_rng()

    def activate(self):
        self.an.start()

    def deactivate(self):
        self.an.stop()

    def _pal_at(self, s, cyclic=False):
        n = len(self._pal)
        if n == 1:
            return np.broadcast_to(self._pal[0], (len(s), 3)).copy()
        if cyclic:
            pos = (np.asarray(s) % 1.0) * n
            i0 = np.floor(pos).astype(int) % n
            f = (pos - np.floor(pos))[:, None]
            return self._pal[i0] * (1 - f) + self._pal[(i0 + 1) % n] * f
        pos = np.clip(s, 0, 1) * (n - 1)
        i0 = np.clip(np.floor(pos).astype(int), 0, n - 2)
        f = (pos - i0)[:, None]
        return self._pal[i0] * (1 - f) + self._pal[i0 + 1] * f

    def render(self, t, dt):
        an, L = self.an, self.layout
        beat = an.beat
        an.beat = max(0.0, beat - dt * 5.5)                 # flash, then close quickly
        if self.style == "pulse":
            self._hue = (self._hue + dt * 0.02 + (0.07 if beat >= 0.99 else 0.0)) % 1.0
            lvl = min(1.0, an.level * 1.3 + beat * 0.35)
            if self.custom_palette:
                col = self._pal_at(self._hue + L.sym * 0.12, cyclic=True)
            else:
                col = srgb_to_linear(hsv_to_rgb(self._hue + L.sym * 0.12, 1.0, 1.0))
            out = col * (0.06 + 0.94 * lvl ** 1.4)
        elif self.style == "vu":
            lvl = min(1.0, an.level * 1.6 + beat * 0.15)
            self._peak = max(lvl, self._peak - dt * 0.45)
            fill = np.clip((lvl - L.sym) / 0.05 + 0.5, 0, 1)
            peak = np.exp(-((L.sym - self._peak) / 0.025) ** 2)
            out = self._pal_at(L.sym) * fill[:, None] + self._pal_at(np.full(L.n, self._peak)) * peak[:, None]
        elif self.style == "random":
            self._rlvl *= np.exp(-dt * 3.0)
            births = self._rng.random(L.n) < (beat >= 0.99) * 0.18 + dt * an.level * 3.0
            if births.any():
                self._rcol[births] = self._pal[self._rng.integers(0, len(self._pal), int(births.sum()))]
                self._rlvl[births] = 1.0
            base = self._pal_at(L.sym) * (0.03 + 0.12 * float(an.bands[:5].mean()))
            out = base + self._rcol * self._rlvl[:, None]
        else:   # spectrum: bass at the bottom middle, treble at the top middle, mirrored left/right
            pos = L.sym * (len(an.bands) - 1)
            v = np.interp(pos, np.arange(len(an.bands)), an.bands)
            out = self._pal_at(L.sym) * (0.03 + 0.97 * v ** 1.6)[:, None] + beat * 0.18
        # brightness follows loudness and jumps on every beat
        pump = 0.55 + 0.45 * min(1.0, an.level * 1.6) + 0.65 * beat
        out = out * pump + self._pal_at(L.sym) * (0.22 * beat * beat)
        if self.breathe:
            out = out * (0.75 + 0.25 * np.sin(2 * np.pi * t * 0.25))
        return np.clip(out, 0, 1).astype(np.float32)
