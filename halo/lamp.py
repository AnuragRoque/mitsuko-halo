"""Bluetooth room lamp that follows the strip (LEDDMX-03-xxxx, the "LED LAMP" app's lights).

The lamp is a single RGB light, so every strip frame is reduced to one colour. Bright, saturated LEDs count
more than dim or grey ones, so a dark scene with a red glow at one edge makes a dim red, not grey. The colour
already has Halo's brightness, warmth and gamma applied, so the lamp's own brightness stays at 100%.

Protocol (taken from the LED LAMP 4.3.7 APK, com.home.net.NetConnectBle; tested on the real lamp):
    service FFE0, characteristic FFE1 (write without response), 9-byte packets
    on / off     7B FF 04 01|00 FF FF FF FF BF
    colour       7B FF 07 RR GG BB FF FF BF
    brightness   7B FF 01 (p*32/100) p 00 FF FF BF      p = 1..100

A BLE lamp holds one phone connection at a time. Programs on this PC share Windows' connection, but the
phone app can't connect while Halo is connected (and the other way round).
"""
import asyncio
import logging
import threading
import time

import numpy as np

log = logging.getLogger("halo.lamp")

CHAR = "0000ffe1-0000-1000-8000-00805f9b34fb"
ZONES = ("all", "top", "left", "right", "bottom")


def cmd_power(on):
    return bytes([0x7B, 0xFF, 0x04, 1 if on else 0, 0xFF, 0xFF, 0xFF, 0xFF, 0xBF])


def cmd_rgb(r, g, b):
    return bytes([0x7B, 0xFF, 0x07, r, g, b, 0xFF, 0xFF, 0xBF])


def cmd_brightness(p):
    p = max(1, min(100, int(p)))
    return bytes([0x7B, 0xFF, 0x01, p * 32 // 100, p, 0x00, 0xFF, 0xFF, 0xBF])


def frame_colour(out, mask=None):
    """One RGB colour (0..255) for a strip frame `out` (n x 3 uint8, already encoded for the LEDs)."""
    f = out[mask] if mask is not None else out
    if not len(f):
        return (0, 0, 0)
    f = f.astype(np.float32) / 255.0
    mx = f.max(axis=1)
    level = float(mx.mean())                            # how bright the strip is overall
    if level < 0.5 / 255:
        return (0, 0, 0)
    sat = (mx - f.min(axis=1)) / np.maximum(mx, 1e-6)
    w = mx * (0.3 + sat)                                 # bright, saturated LEDs decide the hue
    c = (f * w[:, None]).sum(axis=0) / max(float(w.sum()), 1e-6)
    c = c / max(float(c.max()), 1e-6) * level
    return tuple(int(v * 255 + 0.5) for v in c)


class _Run:
    """One worker thread with its own loop and events, so a quick off/on can't mix two runs up."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = None
        self.wake = None
        self.stop = None
        self.client = None
        self.sent = None

    def alive(self):
        return self.thread is not None and self.thread.is_alive() and not self.stop.is_set()


class BleLamp:
    """Keeps the lamp connected on its own asyncio thread. `push()` is cheap and safe to call every frame."""

    def __init__(self, cfg, on_change=None):
        self.cfg = cfg                       # the live cfg["lamp"] dict
        self.on_change = on_change           # called when the remembered address changes
        self.status = "off"                  # off | searching | connecting | connected | error
        self.note = ""
        self.name = None
        self.rgb = (0, 0, 0)
        self._want = None                    # (power, rgb) the strip wants
        self._last_push = 0.0
        self._mask_key = None
        self._mask = None
        self._run = None
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- control (any thread)
    @property
    def running(self):
        r = self._run
        return r is not None and r.alive()

    def start(self):
        with self._lock:
            if self.running:
                return
            r = _Run()
            ready = threading.Event()

            def work():
                asyncio.set_event_loop(r.loop)
                r.wake, r.stop = asyncio.Event(), asyncio.Event()
                ready.set()
                try:
                    r.loop.run_until_complete(self._main(r))
                finally:
                    r.loop.close()

            r.thread = threading.Thread(target=work, name="halo-lamp", daemon=True)
            r.thread.start()
            ready.wait()
            self._want = None
            self._run = r
            self.status, self.note = "searching", "Looking for the lamp…"
        log.info("lamp output started")

    def stop(self, off=False):
        with self._lock:
            r, self._run = self._run, None
            if r is None or not r.alive():
                self.status, self.note = "off", ""
                return
            self.status, self.note = "off", ""
        try:
            asyncio.run_coroutine_threadsafe(self._shutdown(r, off), r.loop).result(timeout=5)
        except Exception:
            pass
        r.thread.join(timeout=3)
        log.info("lamp output stopped")

    def push(self, out, power, layout):
        """Hand over the newest strip frame. Reduced to one colour at most `max_hz` times a second."""
        r = self._run
        if r is None:
            return
        now = time.perf_counter()
        if now - self._last_push < 1.0 / max(1, int(self.cfg.get("max_hz", 20))):
            return
        self._last_push = now
        lit = bool(power) or bool(out.any())             # follow the fade-out, then switch off
        rgb = frame_colour(out, self._zone_mask(layout)) if lit else (0, 0, 0)
        want = (lit, rgb)
        if want != self._want:
            self._want = want
            self.rgb = rgb
            try:
                r.loop.call_soon_threadsafe(r.wake.set)
            except RuntimeError:                         # that run has just ended
                pass

    def _zone_mask(self, layout):
        zone = self.cfg.get("zone", "all")
        key = (zone, layout.n, tuple(layout.segments))
        if key != self._mask_key:
            self._mask_key = key
            self._mask = None if zone not in ZONES[1:] else (layout.side == zone)
        return self._mask

    # ---------------------------------------------------------------- worker thread
    def _say(self, r, status, note):
        if self._run is r:                               # an old run never overwrites the current status
            self.status, self.note = status, note

    def _match(self, dev, adv):
        name = dev.name or adv.local_name or ""
        return dev.address == self.cfg.get("address") or name.startswith(self.cfg.get("name_prefix", "LEDDMX"))

    @staticmethod
    async def _pause(r, seconds):
        try:
            await asyncio.wait_for(r.stop.wait(), seconds)
        except asyncio.TimeoutError:
            pass

    async def _main(self, r):
        try:
            from bleak import BleakClient, BleakScanner
        except ImportError:
            self._say(r, "error", "Needs the bleak package: pip install bleak")
            log.warning("lamp output: bleak is not installed")
            return
        while not r.stop.is_set():
            try:
                self._say(r, "searching", "Looking for the lamp…")
                dev = await BleakScanner.find_device_by_filter(self._match, timeout=6.0)
                if r.stop.is_set():
                    break
                if dev is None:
                    self._say(r, "searching", "Lamp not found. Is it on, and is no phone connected to it?")
                    await self._pause(r, 4)
                    continue
                self.name = dev.name or dev.address
                self._say(r, "connecting", f"Connecting to {self.name}…")
                lost = asyncio.Event()

                def dropped(_client, lost=lost):
                    r.loop.call_soon_threadsafe(lost.set)
                    r.loop.call_soon_threadsafe(r.wake.set)

                client = BleakClient(dev, disconnected_callback=dropped)
                await client.connect(timeout=15.0)
                r.client = client
                if r.stop.is_set():
                    break
                if self.cfg.get("address") != dev.address:
                    self.cfg["address"] = dev.address
                    if self.on_change:
                        self.on_change()
                self._say(r, "connected", self.name)
                log.info("lamp connected: %s (%s)", self.name, dev.address)
                await client.write_gatt_char(CHAR, cmd_brightness(100), response=False)
                await self._stream(r, client, lost)
                if not r.stop.is_set():
                    log.info("lamp connection lost")
            except Exception as e:
                self._say(r, "error", f"Couldn't reach the lamp ({type(e).__name__}). Retrying…")
                log.warning("lamp: %s", e)
            finally:
                client, r.client = r.client, None
                if client is not None and client.is_connected and not r.stop.is_set():
                    try:
                        await client.disconnect()
                    except Exception:
                        pass
            if not r.stop.is_set():
                await self._pause(r, 3)
        c = r.client
        if c is not None and c.is_connected:                   # stopped while connecting
            try:
                await c.disconnect()
            except Exception:
                pass

    async def _stream(self, r, client, lost):
        r.sent = None
        lamp_on = None
        while not lost.is_set() and not r.stop.is_set():
            r.wake.clear()
            want = self._want
            if want is None or want == r.sent:
                await r.wake.wait()
                continue
            on, rgb = want
            if on != lamp_on:
                await client.write_gatt_char(CHAR, cmd_power(on), response=False)
                lamp_on = on
                await asyncio.sleep(0.03)
            if on:
                await client.write_gatt_char(CHAR, cmd_rgb(*rgb), response=False)
            r.sent = want
            await asyncio.sleep(0.03)                    # let the lamp breathe between packets

    @staticmethod
    async def _shutdown(r, off):
        r.stop.set()
        r.wake.set()
        c = r.client
        if c is not None and c.is_connected:
            try:
                if off:
                    await c.write_gatt_char(CHAR, cmd_power(False), response=True)
                await c.disconnect()
            except Exception:
                pass
