"""Driver for the CH340 'AStrip' LED controller.

Protocol (observed from Ambit 3.8.0, 460800 baud 8N1):
    AA 55 | cmd | len_hi len_lo | payload | 0D 0A
    cmd 00, len 0         hello; the strip answers cmd 00 with 13 info bytes
                          (byte 0 = device id 0x40, bytes 8..12 = LEDs per segment)
    cmd 01, len 1 + 3N    payload = 00 + N x (R, G, B)
    strip -> cmd 02 len 1 status byte (ignored)
"""
import logging
import time

import numpy as np
import serial
from serial.tools import list_ports

log = logging.getLogger("halo.device")

VID, PID = 0x1A86, 0x7523
HELLO = b"\xAA\x55\x00\x00\x00\r\n"


def find_port(preferred="auto"):
    if preferred and preferred != "auto":
        return preferred
    for p in list_ports.comports():
        if p.vid == VID and p.pid == PID:
            return p.device
    return None


class LedDevice:
    def __init__(self, n=80, port="auto", baud=460800):
        self.n = n
        self.pref = port
        self.baud = baud
        self.ser = None
        self.port = None
        self.info = None
        self.status = "disconnected"      # connected | busy | disconnected
        self._next_try = 0.0
        self.set_count(n)

    def set_count(self, n):
        self.n = int(n)
        self._header = b"\xAA\x55\x01" + (1 + 3 * self.n).to_bytes(2, "big") + b"\x00"

    def layout_segments(self):
        """LED layout from the strip's own info bytes [bottomA, bottomB, left, top, right] (AStrip 5:
        13, 13, 14, 26, 14), as clockwise segments from the bottom of the left side."""
        segs = (self.info or {}).get("segments")
        if not segs or len(segs) != 5 or not all(segs):
            return None
        b1, b2, left, top, right = segs
        return [["left", left], ["top", top], ["right", right], ["bottom", b1 + b2]]

    def connect(self):
        port = find_port(self.pref)
        if not port:
            self.status = "disconnected"
            return False
        try:
            s = serial.Serial(port, self.baud, timeout=0.3, write_timeout=0.5)
        except serial.SerialException as e:
            msg = str(e)
            self.status = "busy" if ("Access is denied" in msg or "PermissionError" in msg) else "disconnected"
            log.warning("open %s failed: %s", port, msg)
            return False
        s.reset_input_buffer()
        s.write(HELLO)
        reply, t = b"", time.time()
        while time.time() - t < 1.0:
            reply += s.read(s.in_waiting or 1)
            if b"\r\n" in reply and len(reply) >= 8:
                break
        self.info = self._parse_info(reply)
        self.ser, self.port, self.status = s, port, "connected"
        log.info("connected %s info=%s", port, self.info)
        return True

    @staticmethod
    def _parse_info(reply):
        i = reply.find(b"\xAA\x55\x00")
        if i < 0 or len(reply) < i + 5:
            return None
        ln = int.from_bytes(reply[i + 3:i + 5], "big")
        body = reply[i + 5:i + 5 + ln]
        info = {"raw": body.hex(" ")}
        if len(body) >= 13:
            info["device_id"] = body[0]
            info["segments"] = list(body[8:13])
            info["led_count"] = sum(body[8:13])
        return info

    def send(self, rgb):
        """rgb: (n, 3) uint8. Returns False when the strip is not available."""
        if self.ser is None:
            if time.time() < self._next_try:
                return False
            self._next_try = time.time() + 2.0
            if not self.connect():
                return False
        try:
            self.ser.write(self._header + np.ascontiguousarray(rgb, np.uint8).tobytes() + b"\r\n")
            waiting = self.ser.in_waiting
            if waiting:
                self.ser.read(waiting)
            return True
        except (serial.SerialException, OSError) as e:
            log.warning("write failed: %s", e)
            self._drop()
            return False

    def _drop(self):
        try:
            self.ser.close()
        except Exception:
            pass
        self.ser = None
        self.status = "disconnected"

    def close(self, blank=True):
        if self.ser is not None and blank:
            try:
                self.ser.write(self._header + bytes(3 * self.n) + b"\r\n")
                self.ser.flush()
            except Exception:
                pass
        if self.ser is not None:
            self._drop()
