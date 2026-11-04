"""Physical LED positions around the monitor."""
import numpy as np

_SIDE_POS = {
    "left": lambda f: (0.0, 1.0 - f),     # bottom -> top
    "top": lambda f: (f, 0.0),            # left -> right
    "right": lambda f: (1.0, f),          # top -> bottom
    "bottom": lambda f: (1.0 - f, 1.0),   # right -> left
}


class Layout:
    def __init__(self, segments, aspect=16 / 9):
        self.segments = [(str(s), int(n)) for s, n in segments]
        xs, ys, sides = [], [], []
        for side, n in self.segments:
            for k in range(n):
                x, y = _SIDE_POS[side]((k + 0.5) / n)
                xs.append(x)
                ys.append(y)
                sides.append(side)
        self.n = len(xs)
        self.x = np.array(xs, np.float32)        # 0 = left edge, 1 = right edge
        self.y = np.array(ys, np.float32)        # 0 = top edge, 1 = bottom edge
        self.side = np.array(sides)
        self.count = {}
        for side, n in self.segments:
            self.count[side] = self.count.get(side, 0) + n

        # Perimeter coordinate u in [0, 1), proportional to physical length.
        lengths = {"left": 1.0, "right": 1.0, "top": aspect, "bottom": aspect}
        total = sum(lengths[s] for s, _ in self.segments)
        u, acc, u_bottom_mid = [], 0.0, 0.0
        for side, n in self.segments:
            L = lengths[side]
            if side == "bottom":
                u_bottom_mid = (acc + L / 2) / total
            for k in range(n):
                u.append((acc + (k + 0.5) / n * L) / total)
            acc += L
        self.u = np.array(u, np.float32)
        # sym: 0 at the bottom middle, 1 at the top middle (mirror-symmetric left/right).
        d = np.abs(((self.u - u_bottom_mid) + 0.5) % 1.0 - 0.5)
        self.sym = (d / 0.5).astype(np.float32)
        # Seamless loop coordinates for noise fields.
        self.cx = np.cos(2 * np.pi * self.u).astype(np.float32)
        self.cy = np.sin(2 * np.pi * self.u).astype(np.float32)
