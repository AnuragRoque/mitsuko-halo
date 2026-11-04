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
        norm = np.clip((db - (self._peak - 42.0)) / 42.0, 0, 1)
        if self._peak.max() < -75:                                     # silence
            norm[:] = 0
        up = norm > self._smooth
        self._smooth = np.where(up, self._smooth + (norm - self._smooth) * 0.65,
                                self._smooth + (norm - self._smooth) * 0.12)
        self.bands = self._smooth.astype(np.float32)
        bass = float(self._smooth[:5].mean())
        self.level = float(self._smooth.mean())
        self._bass_avg = 0.96 * self._bass_avg + 0.04 * bass
        now = time.monotonic()
        if bass > self._bass_avg * 1.3 + 0.04 and bass > 0.35 and now - self._last_beat > 0.14:
            self._last_beat = now
            self.beat = 1.0


class MusicMode:
    smooth = False

    def __init__(self, layout, analyzer, style="spectrum", palette=None):
        self.layout = layout
        self.an = analyzer
        self.style = style
        pal = palette or ["#ff0055", "#ff6a00", "#ffd000", "#00e0ff", "#7a5cff"]
        self._pal = srgb_to_linear(np.array([hex_to_rgb(c) for c in pal], np.float32))
        self._hue = 0.0

    def activate(self):
        self.an.start()

    def deactivate(self):
        self.an.stop()

    def _pal_at(self, s):
        n = len(self._pal)
        pos = np.clip(s, 0, 1) * (n - 1)
        i0 = np.clip(np.floor(pos).astype(int), 0, n - 2)
        f = (pos - i0)[:, None]
        return self._pal[i0] * (1 - f) + self._pal[i0 + 1] * f

    def render(self, t, dt):
        an, L = self.an, self.layout
        beat = an.beat
        an.beat = max(0.0, beat - dt * 4.0)
        if self.style == "pulse":
            self._hue = (self._hue + dt * 0.02 + (0.07 if beat >= 0.99 else 0.0)) % 1.0
            lvl = min(1.0, an.level * 1.3 + beat * 0.35)
            col = srgb_to_linear(hsv_to_rgb(self._hue + L.sym * 0.12, 1.0, 1.0))
            return (col * (0.06 + 0.94 * lvl ** 1.4)).astype(np.float32)
        # spectrum: bass at the bottom middle, treble at the top middle, mirrored left/right
        pos = L.sym * (len(an.bands) - 1)
        v = np.interp(pos, np.arange(len(an.bands)), an.bands)
        col = self._pal_at(L.sym) * (0.03 + 0.97 * v ** 1.6)[:, None]
        col += beat * 0.18
        return np.clip(col, 0, 1).astype(np.float32)
