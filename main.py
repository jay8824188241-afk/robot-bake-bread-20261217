#!/usr/bin/env python3
"""Draw a tiny flour-dusted robot proudly presenting a lopsided sourdough.

Pure standard library: the scene is rasterised at 2x with simple shape
primitives, box-downsampled for smooth edges, and encoded as a PNG by hand.
Deterministic: no randomness, no clock, no external assets.
"""
import math
import os
import struct
import sys
import zlib

SIZE = 1024
SS = 2                      # supersampling factor
S = SIZE * SS               # raster size


def C(hexstr):
    h = hexstr.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


# palette -----------------------------------------------------------------
WALL_TOP, WALL_BOT = C("#ffe9c9"), C("#ffd9a8")
FLOOR_A, FLOOR_B = C("#c97e4e"), C("#b96f42")
CREAM = C("#fff6e8")
INK = C("#3a2a33")
TEAL, TEAL_D, TEAL_L = C("#3fb8a6"), C("#2b8a7d"), C("#7fd8c8")
FACE = C("#20303c")
EYE = C("#bff3ff")
CHEEK = C("#ff9d9d")
CORAL = C("#ff7a66")
GOLD, GOLD_D, GOLD_L = C("#e39a3b"), C("#b96a1e"), C("#f6c26b")
CRUST_CUT = C("#ffe3ae")
WHITE = C("#ffffff")
WOOD = C("#9c5a33")
SKY = C("#aee3f5")
LEAF = C("#5da65d")


class Canvas:
    def __init__(self):
        self.px = bytearray(S * S * 3)
        self._blend_tables = {}

    def fill_gradient(self, top, bot, y0=0, y1=SIZE):
        for yy in range(int(y0 * SS), int(y1 * SS)):
            t = (yy / SS - y0) / max(1.0, (y1 - y0))
            rgb = tuple(int(top[k] + (bot[k] - top[k]) * t) for k in range(3))
            row = bytes(rgb) * S
            self.px[yy * S * 3:(yy + 1) * S * 3] = row

    def _span(self, yy, xa, xb, rgb, alpha):
        """Fill one raster row between scene coords xa..xb."""
        if yy < 0 or yy >= S:
            return
        x0 = max(0, int(math.ceil(xa * SS)))
        x1 = min(S - 1, int(math.floor(xb * SS)))
        if x1 < x0:
            return
        base = yy * S * 3
        lo, hi = base + x0 * 3, base + (x1 + 1) * 3
        if alpha >= 1.0:
            self.px[lo:hi] = bytes(rgb) * (x1 - x0 + 1)
        else:
            # blend via a 256-entry table for dst*(1-a), then a SWAR add of
            # the constant src*a pattern (per-byte sums stay <= 255)
            table = self._blend_tables.get(alpha)
            if table is None:
                table = bytes(int(v * (1.0 - alpha)) for v in range(256))
                self._blend_tables[alpha] = table
            dst = bytes(self.px[lo:hi]).translate(table)
            src = bytes(int(c * alpha) for c in rgb) * (x1 - x0 + 1)
            n = hi - lo
            blended = (int.from_bytes(dst, "big") + int.from_bytes(src, "big")
                       ).to_bytes(n, "big")
            self.px[lo:hi] = blended

    def ellipse(self, cx, cy, rx, ry, rgb, alpha=1.0, rot=0.0):
        # scanline: solve ((dx*ca+dy*sa)/rx)^2 + ((-dx*sa+dy*ca)/ry)^2 <= 1
        ca, sa = math.cos(rot), math.sin(rot)
        y_ext = math.sqrt((rx * sa) ** 2 + (ry * ca) ** 2)
        a = (ca / rx) ** 2 + (sa / ry) ** 2
        for yy in range(int((cy - y_ext) * SS), int((cy + y_ext) * SS) + 1):
            dy = yy / SS - cy
            b = 2 * dy * ca * sa * (1 / rx ** 2 - 1 / ry ** 2)
            c = (dy * sa / rx) ** 2 + (dy * ca / ry) ** 2 - 1
            disc = b * b - 4 * a * c
            if disc < 0:
                continue
            root = math.sqrt(disc)
            self._span(yy, cx + (-b - root) / (2 * a), cx + (-b + root) / (2 * a),
                       rgb, alpha)

    def circle(self, cx, cy, r, rgb, alpha=1.0):
        self.ellipse(cx, cy, r, r, rgb, alpha)

    def rrect(self, x, y, w, h, rad, rgb, alpha=1.0):
        rad = min(rad, w / 2, h / 2)
        cx = x + w / 2
        for yy in range(int(y * SS), int((y + h) * SS) + 1):
            py = yy / SS
            if y + rad <= py <= y + h - rad:
                half = w / 2
            else:
                edge = y + rad if py < y + rad else y + h - rad
                d2 = rad * rad - (py - edge) ** 2
                if d2 < 0:
                    continue
                half = w / 2 - rad + math.sqrt(d2)
            self._span(yy, cx - half, cx + half, rgb, alpha)

    def rect(self, x, y, w, h, rgb, alpha=1.0):
        self.rrect(x, y, w, h, 0.01, rgb, alpha)

    def poly(self, pts, rgb, alpha=1.0):
        ys = [p[1] for p in pts]
        n = len(pts)
        for yy in range(int(min(ys) * SS), int(max(ys) * SS) + 1):
            py = yy / SS
            hits = []
            for i in range(n):
                xi, yi = pts[i]
                xj, yj = pts[(i + 1) % n]
                if (yi > py) != (yj > py):
                    hits.append(xi + (py - yi) * (xj - xi) / (yj - yi))
            hits.sort()
            for k in range(0, len(hits) - 1, 2):
                self._span(yy, hits[k], hits[k + 1], rgb, alpha)

    def line(self, x1, y1, x2, y2, width, rgb, alpha=1.0):
        vx, vy = x2 - x1, y2 - y1
        length = math.hypot(vx, vy) or 1.0
        nx, ny = -vy / length * width / 2, vx / length * width / 2
        self.poly([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny),
                   (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)], rgb, alpha)
        self.circle(x1, y1, width / 2, rgb, alpha)
        self.circle(x2, y2, width / 2, rgb, alpha)

    def arc(self, cx, cy, rx, ry, a0, a1, width, rgb, alpha=1.0, steps=48):
        prev = None
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            p = (cx + rx * math.cos(a), cy + ry * math.sin(a))
            if prev:
                self.line(prev[0], prev[1], p[0], p[1], width, rgb, alpha)
            prev = p

    def sparkle(self, cx, cy, r, rgb):
        self.poly([(cx, cy - r), (cx + r * 0.22, cy - r * 0.22), (cx + r, cy),
                   (cx + r * 0.22, cy + r * 0.22), (cx, cy + r),
                   (cx - r * 0.22, cy + r * 0.22), (cx - r, cy),
                   (cx - r * 0.22, cy - r * 0.22)], rgb)

    @staticmethod
    def _avg_bytes(a, b):
        """Per-byte floor((a+b)/2) for equal-length bytes, SWAR-style."""
        n = len(a)
        ai, bi = int.from_bytes(a, "big"), int.from_bytes(b, "big")
        mask = int.from_bytes(b"\x7f" * n, "big")
        return ((ai & bi) + (((ai ^ bi) >> 1) & mask)).to_bytes(n, "big")

    def downsample(self):
        # per channel plane: average column pairs, then row pairs
        out = bytearray(SIZE * SIZE * 3)
        for k in range(3):
            plane = bytes(self.px[k::3])               # S x S
            horiz = self._avg_bytes(plane[0::2], plane[1::2])   # SIZE x S
            even = b"".join(horiz[y * SIZE:(y + 1) * SIZE]
                            for y in range(0, S, 2))
            odd = b"".join(horiz[y * SIZE:(y + 1) * SIZE]
                           for y in range(1, S, 2))
            out[k::3] = self._avg_bytes(even, odd)
        return bytes(out)


def draw_scene(cv):
    # ---- room ----------------------------------------------------------
    cv.fill_gradient(WALL_TOP, WALL_BOT, 0, 1024)
    # soft sun glow upper left
    for r, a in ((430, 0.10), (320, 0.12), (220, 0.14)):
        cv.circle(180, 150, r, WHITE, a)
    # wall tiles (faint)
    for gx in range(0, 1025, 128):
        cv.line(gx, 0, gx, 800, 3, WHITE, 0.16)
    for gy in range(0, 801, 128):
        cv.line(0, gy, 1024, gy, 3, WHITE, 0.16)

    # arched window, left
    cv.rrect(64, 96, 232, 360, 110, WOOD)
    cv.rrect(84, 116, 192, 320, 92, SKY)
    cv.circle(150, 205, 42, C("#fff3b0"))
    cv.ellipse(205, 300, 70, 26, WHITE, 0.85)
    cv.ellipse(140, 345, 58, 22, WHITE, 0.7)
    cv.line(180, 116, 180, 436, 12, WOOD)
    cv.line(84, 285, 276, 285, 12, WOOD)
    cv.rrect(48, 448, 264, 26, 10, WOOD)
    # plant on sill
    cv.poly([(238, 448), (286, 448), (276, 402), (248, 402)], CORAL)
    for ang in (-0.9, -0.45, 0.0, 0.45, 0.9):
        cv.ellipse(262 + 34 * math.sin(ang), 378 - 26 * math.cos(ang), 13, 30,
                   LEAF, 1.0, rot=ang)

    # shelf with jars, right
    cv.rrect(742, 300, 238, 20, 8, WOOD)
    for jx, jc, jh in ((770, C("#f2b8c6"), 74), (842, C("#b8ddf2"), 96), (918, C("#f7e3a1"), 64)):
        cv.rrect(jx, 300 - jh, 52, jh, 12, jc)
        cv.rrect(jx - 3, 300 - jh - 16, 58, 18, 7, WOOD)
        cv.ellipse(jx + 26, 300 - jh / 2, 15, jh / 3.2, WHITE, 0.45)
    # hanging lamp
    cv.line(856, 0, 856, 96, 8, INK)
    cv.poly([(788, 168), (924, 168), (884, 92), (828, 92)], CORAL)
    cv.circle(856, 176, 26, C("#ffe9a3"))
    for r, a in ((120, 0.10), (80, 0.12)):
        cv.circle(856, 190, r, C("#ffe9a3"), a)

    # floor
    cv.rect(0, 800, 1024, 224, FLOOR_A)
    for i, fy in enumerate(range(800, 1024, 56)):
        cv.rect(0, fy, 1024, 28, FLOOR_B if i % 2 else FLOOR_A)
        cv.line(0, fy, 1024, fy, 4, WOOD, 0.55)
    for fx in (140, 420, 700, 920):
        cv.line(fx, 800, fx - 60, 1024, 4, WOOD, 0.4)
    # rug
    cv.ellipse(512, 928, 330, 74, C("#e86a5e"))
    cv.ellipse(512, 928, 292, 60, C("#f2826f"))
    cv.ellipse(512, 928, 240, 46, C("#f6a08d"))

    # counter hints at edges (keeps centre clear)
    cv.rrect(-30, 640, 210, 170, 18, C("#8a5a3b"))
    cv.rrect(-30, 624, 226, 34, 14, C("#a9713f"))
    cv.rrect(852, 640, 210, 170, 18, C("#8a5a3b"))
    cv.rrect(836, 624, 226, 34, 14, C("#a9713f"))
    # flour sack left, rolling pin right
    cv.rrect(38, 540, 104, 92, 26, CREAM)
    cv.rrect(38, 540, 104, 30, 14, C("#e8d3ae"))
    cv.ellipse(90, 592, 30, 20, GOLD_L)
    cv.line(880, 596, 972, 566, 34, C("#d9a05f"))
    cv.line(862, 602, 886, 594, 16, WOOD)
    cv.line(966, 568, 990, 560, 16, WOOD)

    # ---- robot body (mostly hidden behind its enormous loaf) ----------
    cv.ellipse(512, 912, 190, 34, C("#7a3f2a"), 0.35)          # ground shadow
    cv.rrect(438, 812, 44, 62, 18, TEAL_D)                     # legs
    cv.rrect(542, 812, 44, 62, 18, TEAL_D)
    cv.ellipse(452, 884, 58, 26, CORAL)                        # shoes
    cv.ellipse(572, 884, 58, 26, CORAL)
    cv.ellipse(436, 876, 30, 13, C("#ffa08f"))
    cv.rrect(392, 468, 240, 356, 74, TEAL_D)                   # torso
    cv.rrect(404, 456, 216, 356, 70, TEAL)
    # apron hem peeking below the loaf, heart and all
    cv.poly([(446, 758), (578, 758), (596, 824), (428, 824)], CREAM)
    cv.circle(497, 790, 13, CORAL)
    cv.circle(527, 790, 13, CORAL)
    cv.poly([(485, 796), (539, 796), (512, 822)], CORAL)

    # arms reaching around the loaf
    cv.line(404, 566, 252, 664, 54, TEAL_D)
    cv.line(620, 566, 772, 684, 54, TEAL_D)
    cv.line(404, 566, 252, 664, 36, TEAL)
    cv.line(620, 566, 772, 684, 36, TEAL)

    # ---- head ----------------------------------------------------------
    cv.rrect(482, 452, 60, 40, 14, TEAL_D)                     # neck
    cv.rrect(356, 298, 312, 196, 88, TEAL_D)                   # shell shadow
    cv.rrect(356, 286, 312, 196, 88, TEAL)                     # shell
    cv.ellipse(448, 330, 104, 40, TEAL_L, 0.85, rot=-0.12)
    cv.circle(352, 392, 30, CORAL)                             # ear dials
    cv.circle(672, 392, 30, CORAL)
    cv.circle(352, 392, 15, C("#ffd166"))
    cv.circle(672, 392, 15, C("#ffd166"))
    cv.rrect(392, 320, 240, 132, 60, FACE)                     # face screen
    cv.ellipse(470, 352, 84, 26, WHITE, 0.10, rot=-0.15)
    cv.arc(462, 394, 30, 30, math.pi * 1.08, math.pi * 1.92, 15, EYE)   # happy eyes
    cv.arc(562, 394, 30, 30, math.pi * 1.08, math.pi * 1.92, 15, EYE)
    cv.poly([(478, 406), (546, 406), (540, 436), (512, 448), (484, 436)],
            C("#ff8fa3"))                                      # delighted smile
    cv.ellipse(512, 436, 17, 9, C("#ff6b8a"))
    cv.ellipse(424, 418, 24, 14, CHEEK, 0.9)                   # cheeks
    cv.ellipse(600, 418, 24, 14, CHEEK, 0.9)

    # chef hat, perched at a proud tilt
    cv.ellipse(448, 258, 76, 54, WHITE)
    cv.ellipse(552, 246, 84, 62, WHITE)
    cv.ellipse(512, 270, 98, 46, WHITE)
    cv.rrect(424, 278, 176, 40, 16, CREAM)
    cv.line(424, 298, 600, 298, 6, C("#e8d3ae"))
    cv.ellipse(492, 244, 42, 22, C("#f3ead9"), 0.9)

    # ---- the lopsided loaf, hugged to its chest ------------------------
    # steam curls rising past its ears
    for sx, ph in ((258, 0.0), (766, 2.2)):
        pts = [(sx + 22 * math.sin(ph + t * 2.6), 540 - t * 110) for t in
               (i / 20 for i in range(21))]
        for a, b in zip(pts, pts[1:]):
            cv.line(a[0], a[1], b[0], b[1], 11, WHITE, 0.4)

    cv.ellipse(528, 648, 304, 152, GOLD_D, 1.0, rot=0.08)      # shadow side
    cv.ellipse(452, 606, 256, 154, GOLD, 1.0, rot=-0.05)       # tall left dome
    cv.ellipse(678, 660, 172, 94, GOLD, 1.0, rot=0.36)         # sagging right end
    cv.ellipse(648, 512, 70, 52, GOLD, 1.0, rot=0.25)          # ambitious extra bump
    cv.ellipse(640, 500, 45, 32, GOLD_L, 1.0, rot=0.25)
    cv.ellipse(430, 570, 198, 98, GOLD_L, 1.0, rot=-0.08)      # lit crown
    cv.ellipse(356, 548, 96, 52, C("#ffd98f"), 0.9, rot=-0.15)
    cv.ellipse(512, 738, 236, 52, GOLD_D, 0.32, rot=0.04)      # toasted underside
    cv.ellipse(500, 700, 262, 92, GOLD, 1.0, rot=0.03)        # round belly
    # scoring slashes: pale leaf-shaped cuts
    for sx, sy, ln, ang in ((322, 584, 54, -0.5), (450, 552, 60, -0.42),
                            (578, 578, 52, -0.3), (692, 644, 42, 0.12)):
        cv.ellipse(sx, sy + 7, ln, 13, GOLD_D, 0.5, rot=ang)
        cv.ellipse(sx, sy, ln, 13, CRUST_CUT, 1.0, rot=ang)
    for fx, fy, fr in ((300, 648, 36), (486, 662, 44), (624, 622, 32), (736, 696, 26)):
        cv.ellipse(fx, fy, fr, fr * 0.55, WHITE, 0.32)         # flour on crust

    # forearms over the crust, so the hug reads at a glance
    cv.line(368, 584, 256, 642, 50, TEAL_D)
    cv.line(656, 600, 768, 664, 50, TEAL_D)
    cv.line(368, 584, 256, 642, 33, TEAL)
    cv.line(656, 600, 768, 664, 33, TEAL)

    # oven mitts gripping both ends of the loaf
    for mx, my, rot in ((238, 648, -0.45), (786, 670, 0.5)):
        cv.ellipse(mx, my, 58, 47, CORAL, 1.0, rot=rot)
        cv.ellipse(mx + (30 if mx < 512 else -30), my - 30, 24, 20, CORAL, 1.0, rot=rot)
        cv.arc(mx, my, 43, 33, 0.3, 2.6, 7, WHITE, 0.55)

    # flour dusted everywhere: hat, shell, cheeks, mitts, floor
    for fx, fy, fr, a in ((398, 312, 30, 0.75), (636, 326, 24, 0.7),
                          (430, 468, 20, 0.6), (606, 470, 22, 0.55),
                          (462, 812, 20, 0.6), (238, 632, 20, 0.8),
                          (786, 654, 18, 0.8), (512, 452, 15, 0.5)):
        cv.ellipse(fx, fy, fr, fr * 0.62, WHITE, a)
    for fx, fy in ((368, 346), (652, 360), (470, 486), (560, 826), (420, 760)):
        cv.circle(fx, fy, 7, WHITE, 0.85)
    cv.ellipse(372, 902, 52, 14, WHITE, 0.55)                  # flour spill
    cv.ellipse(656, 908, 64, 16, WHITE, 0.5)
    cv.circle(310, 884, 12, WHITE, 0.6)
    cv.circle(716, 884, 10, WHITE, 0.6)

    # sparkles of pride
    for sx, sy, sr in ((806, 210, 26), (880, 470, 22), (150, 512, 20),
                       (512, 116, 24), (238, 150, 20)):
        cv.sparkle(sx, sy, sr, C("#ffcf5c"))
    # floating flour motes
    for fx, fy, fr in ((282, 330, 9), (760, 340, 8), (226, 760, 8),
                       (800, 780, 9), (660, 140, 7), (340, 120, 7)):
        cv.circle(fx, fy, fr, WHITE, 0.75)


def encode_png(rgb):
    raw = bytearray()
    stride = SIZE * 3
    for y in range(SIZE):
        raw.append(0)
        raw.extend(rgb[y * stride:(y + 1) * stride])

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def main(argv):
    out = argv[1] if len(argv) > 1 else "/output/entry.png"
    cv = Canvas()
    draw_scene(cv)
    png = encode_png(cv.downsample())
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(png) <= 1024 * 1024, len(png)
    parent = os.path.dirname(os.path.abspath(out))
    os.makedirs(parent, exist_ok=True)
    with open(out, "wb") as fh:
        fh.write(png)
    print(f"wrote {out}: {SIZE}x{SIZE}, {len(png)} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
