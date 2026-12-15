#!/usr/bin/env python3
"""One picture: the little baker and the loaf that got away from it.

A flour-white kitchen robot hoists its first sourdough overhead, grinning
while the loaf sags off the board. Everything is standard library: shapes
are span-painted at double size, averaged down to 1024x1024, and encoded
as a PNG by hand with zlib and struct.
"""

import math
import os
import shutil
import struct
import sys
import zlib
from pathlib import Path

SIZE = 1024          # final picture is SIZE x SIZE pixels
SS = 2               # supersampling factor while painting
W = SIZE * SS        # canvas width/height in device pixels

# Warm animated-film palette, as (red, green, blue) triples.
INK = (91, 58, 41)          # soft brown outline
WALL_TOP = (250, 222, 178)
WALL_LOW = (238, 183, 128)
WOOD = (154, 90, 51)
WOOD_DARK = (116, 64, 36)
WOOD_LIGHT = (196, 132, 79)
TEAL = (63, 167, 160)
TEAL_LIGHT = (126, 211, 201)
TEAL_DARK = (38, 116, 112)
CREAM = (255, 246, 226)
FACE = (255, 238, 205)
APRON = (255, 250, 238)
FLOUR = (255, 255, 252)
CRUST = (214, 141, 66)
CRUST_LIGHT = (242, 186, 104)
CRUST_DARK = (164, 94, 40)
CRUMB = (250, 224, 168)
AMBER = (255, 176, 32)
PINK = (247, 145, 140)
RED = (206, 74, 62)
SKY = (178, 222, 235)
LEAF = (96, 160, 92)


def blend_colour(a, b, t):
    """Mix colour a toward colour b by fraction t."""
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    """A tiny span-based raster painter over an RGB bytearray."""

    def __init__(self):
        self.buf = bytearray(W * W * 3)

    def span(self, y, x0, x1, colour, alpha=1.0):
        """Paint one horizontal run of device pixels on row y."""
        if y < 0 or y >= W:
            return
        x0 = max(0, x0)
        x1 = min(W - 1, x1)
        if x1 < x0:
            return
        base = (y * W + x0) * 3
        count = x1 - x0 + 1
        if alpha >= 0.999:
            self.buf[base:base + count * 3] = bytes(colour) * count
        else:
            keep = 1.0 - alpha
            r, g, b = colour
            buf = self.buf
            for i in range(base, base + count * 3, 3):
                buf[i] = round(buf[i] * keep + r * alpha)
                buf[i + 1] = round(buf[i + 1] * keep + g * alpha)
                buf[i + 2] = round(buf[i + 2] * keep + b * alpha)

    def rect(self, x, y, w, h, colour, alpha=1.0):
        for yy in range(round(y * SS), round((y + h) * SS)):
            self.span(yy, round(x * SS), round((x + w) * SS) - 1, colour, alpha)

    def vgrad(self, x, y, w, h, top, bottom):
        """Rectangle filled with a vertical colour gradient."""
        rows = round(h * SS)
        for i in range(rows):
            colour = blend_colour(top, bottom, i / max(1, rows - 1))
            self.span(round(y * SS) + i, round(x * SS),
                      round((x + w) * SS) - 1, colour)

    def ellipse(self, cx, cy, rx, ry, colour, alpha=1.0, grad_to=None):
        top = round((cy - ry) * SS)
        bottom = round((cy + ry) * SS)
        for yy in range(top, bottom + 1):
            t = (yy / SS - cy) / ry
            if abs(t) > 1.0:
                continue
            half = rx * math.sqrt(1.0 - t * t)
            fill = colour
            if grad_to is not None:
                fill = blend_colour(colour, grad_to, (t + 1.0) / 2.0)
            self.span(yy, round((cx - half) * SS),
                      round((cx + half) * SS), fill, alpha)

    def ellipse_o(self, cx, cy, rx, ry, colour, alpha=1.0, grad_to=None,
                  outline=5):
        """Ellipse with a soft brown outline painted underneath."""
        self.ellipse(cx, cy, rx + outline, ry + outline, INK, alpha)
        self.ellipse(cx, cy, rx, ry, colour, alpha, grad_to)

    def rrect(self, x, y, w, h, radius, colour, alpha=1.0, grad_to=None):
        self.rect(x + radius, y, w - 2 * radius, h, colour, alpha)
        self.rect(x, y + radius, w, h - 2 * radius, colour, alpha)
        for cx, cy in ((x + radius, y + radius), (x + w - radius, y + radius),
                       (x + radius, y + h - radius),
                       (x + w - radius, y + h - radius)):
            self.ellipse(cx, cy, radius, radius, colour, alpha)
        if grad_to is not None:
            # A translucent wash low on the shape fakes the gradient.
            self.rect(x + radius, y + h * 0.55, w - 2 * radius, h * 0.45,
                      grad_to, 0.35 * alpha)

    def rrect_o(self, x, y, w, h, radius, colour, alpha=1.0, outline=5):
        self.rrect(x - outline, y - outline, w + 2 * outline,
                   h + 2 * outline, radius + outline, INK, alpha)
        self.rrect(x, y, w, h, radius, colour, alpha)

    def poly(self, points, colour, alpha=1.0):
        """Scanline polygon fill; points are (x, y) in picture space."""
        ys = [p[1] for p in points]
        top = round(min(ys) * SS)
        bottom = round(max(ys) * SS)
        edges = list(zip(points, points[1:] + points[:1]))
        for yy in range(top, bottom + 1):
            py = yy / SS
            hits = []
            for (x1, y1), (x2, y2) in edges:
                if (y1 <= py < y2) or (y2 <= py < y1):
                    hits.append(x1 + (py - y1) * (x2 - x1) / (y2 - y1))
            hits.sort()
            for i in range(0, len(hits) - 1, 2):
                self.span(yy, round(hits[i] * SS),
                          round(hits[i + 1] * SS), colour, alpha)

    def line(self, x1, y1, x2, y2, width, colour, alpha=1.0):
        """Thick round-capped line, stamped as a chain of small discs."""
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(1, int(dist * SS / 2))
        for i in range(steps + 1):
            t = i / steps
            self.ellipse(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t,
                         width / 2, width / 2, colour, alpha)

    def poly_o(self, points, colour, alpha=1.0, outline=5):
        self.poly(points, colour, alpha)
        ring = points + points[:1]
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            self.line(x1, y1, x2, y2, outline, INK, alpha)

    def arc(self, cx, cy, rx, ry, start, end, width, colour, alpha=1.0):
        steps = max(8, int(abs(end - start) * max(rx, ry) * SS / 3))
        prev = None
        for i in range(steps + 1):
            ang = start + (end - start) * i / steps
            point = (cx + rx * math.cos(ang), cy + ry * math.sin(ang))
            if prev is not None:
                self.line(prev[0], prev[1], point[0], point[1],
                           width, colour, alpha)
            prev = point

    def sparkle(self, cx, cy, size, colour=(255, 214, 92), alpha=0.95):
        pts = [(cx, cy - size), (cx + size * 0.22, cy - size * 0.22),
               (cx + size, cy), (cx + size * 0.22, cy + size * 0.22),
               (cx, cy + size), (cx - size * 0.22, cy + size * 0.22),
               (cx - size, cy), (cx - size * 0.22, cy - size * 0.22)]
        self.poly(pts, colour, alpha)


# A tiny 5x7 bitmap font, just the letters the sign needs.
FONT = {
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    "C": ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "I": ["11111", "00100", "00100", "00100", "00100", "00100", "11111"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "V": ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
    "D": ["11100", "10010", "10001", "10001", "10001", "10010", "11100"],
    "!": ["00100", "00100", "00100", "00100", "00100", "00000", "00100"],
    " ": ["00000"] * 7,
}


def draw_text(cv, text, cx, cy, scale, colour):
    """Centre a line of bitmap text on (cx, cy)."""
    width = len(text) * 6 * scale - scale
    x = cx - width / 2
    y = cy - 7 * scale / 2
    for ch in text:
        glyph = FONT[ch]
        for row, bits in enumerate(glyph):
            for col, bit in enumerate(bits):
                if bit == "1":
                    cv.rrect(x + col * scale, y + row * scale,
                             scale * 0.92, scale * 0.92, scale * 0.3, colour)
        x += 6 * scale


class FlourDust:
    """Seeded scatter of dots, so every run dusts the scene identically."""

    def __init__(self, seed=20261214):
        self.state = seed

    def next(self):
        self.state = (self.state * 1103515245 + 12345) % (2 ** 31)
        return self.state / 2 ** 31

    def scatter(self, cv, cx, cy, rx, ry, count, colour, alpha, size=3.0):
        for _ in range(count):
            ang = self.next() * 2 * math.pi
            rad = math.sqrt(self.next())
            x = cx + math.cos(ang) * rad * rx
            y = cy + math.sin(ang) * rad * ry
            r = size * (0.5 + self.next())
            cv.ellipse(x, y, r, r * 0.8, colour, alpha)


def paint_kitchen(cv):
    """Warm wall, arched window, shelf, sign and the wooden counter."""
    cv.vgrad(0, 0, SIZE, 900, WALL_TOP, WALL_LOW)
    # Soft pool of window light across the middle of the wall.
    cv.ellipse(430, 470, 560, 430, (255, 240, 205), 0.35)

    # Arched window on the left, morning sky and a round sun.
    cv.rrect_o(58, 150, 196, 300, 92, SKY, outline=7)
    cv.ellipse(150, 238, 44, 44, (255, 224, 130))
    cv.ellipse(196, 300, 58, 24, (255, 255, 255), 0.85)
    cv.ellipse(112, 348, 66, 26, (255, 255, 255), 0.8)
    cv.line(156, 158, 156, 442, 9, WOOD_DARK)
    cv.line(66, 306, 246, 306, 9, WOOD_DARK)
    cv.rect(44, 442, 224, 20, WOOD)
    # A little herb pot on the sill.
    cv.poly_o([(196, 442), (238, 442), (230, 408), (204, 408)], RED)
    for dx, dy in ((-14, -34), (0, -46), (14, -34), (-6, -24), (8, -26)):
        cv.ellipse(217 + dx, 408 + dy, 15, 20, LEAF)

    # Shelf on the right with jars and a hanging pan.
    cv.rect(792, 268, 196, 16, WOOD)
    cv.rect(806, 284, 14, 34, WOOD_DARK)
    cv.rect(956, 284, 14, 34, WOOD_DARK)
    for x, w, h, lid in ((812, 44, 66, RED), (868, 52, 84, TEAL_DARK),
                         (932, 42, 58, AMBER)):
        cv.rrect_o(x, 268 - h, w, h, 10, (255, 244, 214), outline=4)
        cv.rect(x - 3, 268 - h - 12, w + 6, 14, lid)
        cv.ellipse(x + w / 2, 268 - h / 2, w * 0.3, h * 0.26, CRUMB, 0.9)
    cv.line(888, 318, 888, 356, 10, INK)
    cv.ellipse_o(888, 408, 52, 52, (120, 128, 138), grad_to=(84, 92, 104))
    cv.ellipse(888, 408, 38, 38, (150, 158, 168))

    # Bunting in the top corners.
    for side in (-1, 1):
        x0 = 512 + side * 512
        x1 = 512 + side * 300
        cv.arc((x0 + x1) / 2, -96, abs(x1 - x0) / 2, 210,
               math.pi * 0.08, math.pi * 0.92, 4, WOOD_DARK, 0.8)
        for i, colour in enumerate((RED, AMBER, TEAL, PINK)):
            t = 0.16 + i * 0.22
            bx = x0 + (x1 - x0) * t
            by = 26 + 44 * math.sin(t * math.pi)
            cv.poly([(bx - 24, by), (bx + 24, by), (bx, by + 46)], colour)

    # Wooden sign over the loaf: the punchline, spelled out.
    cv.line(330, 0, 356, 34, 5, WOOD_DARK)
    cv.line(694, 0, 668, 34, 5, WOOD_DARK)
    cv.rrect_o(252, 30, 520, 74, 16, WOOD, outline=6)
    cv.rrect(266, 42, 492, 50, 12, WOOD_LIGHT)
    draw_text(cv, "LOAF ACHIEVED!", 514, 69, 6.4, (92, 48, 24))
    draw_text(cv, "LOAF ACHIEVED!", 512, 67, 6.4, CREAM)

    # Counter the robot stands on, with plank seams.
    cv.vgrad(0, 898, SIZE, 126, WOOD_LIGHT, WOOD)
    cv.rect(0, 890, SIZE, 14, WOOD_DARK)
    for x in (128, 330, 560, 790):
        cv.line(x, 906, x - 26, 1024, 5, WOOD_DARK, 0.55)
    cv.ellipse(512, 916, 330, 30, (90, 48, 26), 0.30)   # robot's shadow


def paint_props(cv, dots):
    """Flour sack, mixing bowl and rolling pin around the robot's feet."""
    # Tipped flour sack on the left, spilling a white heap.
    cv.ellipse(196, 902, 118, 26, FLOUR, 0.95)
    cv.poly_o([(96, 902), (120, 776), (196, 742), (268, 786), (292, 902)],
              (232, 205, 164))
    cv.poly([(120, 776), (196, 742), (268, 786), (244, 812), (196, 782),
             (146, 810)], (250, 232, 196))
    cv.ellipse(196, 792, 62, 26, FLOUR)
    cv.rrect(150, 824, 92, 44, 8, (250, 240, 216))
    cv.arc(196, 848, 30, 16, math.pi * 1.05, math.pi * 1.95, 6, CRUST_DARK)
    cv.line(168, 856, 224, 856, 6, CRUST_DARK)
    dots.scatter(cv, 210, 900, 130, 20, 46, FLOUR, 0.9, 3.4)

    # Mixing bowl on the right with dough rising over the rim.
    cv.ellipse(826, 908, 104, 20, (90, 48, 26), 0.28)
    cv.poly_o([(724, 838), (928, 838), (892, 912), (760, 912)], TEAL)
    cv.ellipse_o(826, 838, 102, 26, TEAL_LIGHT)
    cv.ellipse(826, 830, 84, 30, CRUMB)
    cv.ellipse(792, 818, 40, 24, (255, 236, 196))
    cv.line(748, 872, 904, 872, 7, TEAL_DARK, 0.7)

    # Rolling pin in front, dusted white.
    cv.line(300, 962, 724, 946, 34, (222, 172, 112))
    cv.line(300, 962, 724, 946, 12, (240, 200, 148))
    cv.line(252, 966, 306, 962, 18, WOOD_DARK)
    cv.line(718, 946, 772, 942, 18, WOOD_DARK)
    dots.scatter(cv, 512, 954, 200, 12, 30, FLOUR, 0.85, 3.0)


def paint_robot(cv, dots):
    """The tiny baker: body, floury apron, proud face, raised arms."""
    # Stubby legs and red shoes, planted wide with pride.
    cv.rrect_o(428, 824, 52, 74, 20, TEAL_DARK)
    cv.rrect_o(544, 824, 52, 74, 20, TEAL_DARK)
    cv.ellipse_o(448, 906, 58, 24, RED, grad_to=(168, 52, 44))
    cv.ellipse_o(576, 906, 58, 24, RED, grad_to=(168, 52, 44))
    dots.scatter(cv, 448, 900, 44, 14, 10, FLOUR, 0.8, 2.6)
    dots.scatter(cv, 576, 900, 44, 14, 10, FLOUR, 0.8, 2.6)

    # Round enamel body.
    cv.ellipse_o(512, 726, 168, 142, TEAL, grad_to=TEAL_DARK, outline=6)
    cv.ellipse(512, 716, 128, 108, TEAL_LIGHT, 0.55)

    # Apron: straps, bib, skirt, pocket, and a great deal of flour.
    cv.line(452, 612, 478, 668, 20, APRON)
    cv.line(572, 612, 546, 668, 20, APRON)
    cv.poly_o([(446, 656), (578, 656), (612, 856), (412, 856)], APRON)
    cv.line(446, 656, 578, 656, 8, (232, 214, 188))
    cv.rrect_o(472, 772, 80, 62, 10, (255, 244, 222), outline=4)
    # A stitched heart on the pocket.
    cv.ellipse(500, 796, 13, 13, RED)
    cv.ellipse(524, 796, 13, 13, RED)
    cv.poly([(488, 802), (536, 802), (512, 830)], RED)
    # Flour handprints and smears all over the apron.
    for hx, hy in ((462, 716), (566, 700), (512, 752)):
        cv.ellipse(hx + 3, hy + 4, 24, 28, (233, 219, 192), 0.95)
        cv.ellipse(hx, hy, 24, 28, FLOUR, 0.92)
        for f in range(4):
            cv.ellipse(hx - 18 + f * 12, hy - 34, 6, 13, FLOUR, 0.92)
    dots.scatter(cv, 512, 756, 92, 96, 90, FLOUR, 0.85, 3.2)

    # Red neckerchief knotted at the throat.
    cv.poly_o([(452, 606), (572, 606), (512, 668)], RED)
    cv.ellipse_o(512, 612, 22, 18, (178, 56, 48))

    # Arms thrown up to the board: shoulder, elbow, mitten hand.
    for sx, ex, ey, hx, hy in ((378, 252, 540, 336, 352),
                               (646, 782, 522, 696, 338)):
        cv.line(sx, 664, ex, ey, 54, INK)
        cv.line(sx, 664, ex, ey, 44, TEAL)
        cv.line(ex, ey, hx, hy, 50, INK)
        cv.line(ex, ey, hx, hy, 40, TEAL)
        cv.ellipse(ex, ey, 30, 30, TEAL_DARK)          # elbow joint
        cv.ellipse_o(hx, hy, 34, 30, TEAL_LIGHT)       # mitten hand
        dots.scatter(cv, hx, hy, 26, 22, 14, FLOUR, 0.9, 2.8)
    cv.ellipse_o(378, 664, 40, 40, TEAL_DARK)          # shoulder joints
    cv.ellipse_o(646, 664, 40, 40, TEAL_DARK)

    # Big dome head with a cream face plate.
    cv.ellipse_o(512, 500, 196, 172, TEAL, grad_to=TEAL_DARK, outline=6)
    cv.ellipse(512, 508, 162, 140, FACE)
    cv.ellipse(512, 470, 162, 104, (255, 246, 226), 0.7)
    # Ear caps.
    cv.ellipse_o(318, 512, 26, 40, TEAL_DARK)
    cv.ellipse_o(706, 512, 26, 40, TEAL_DARK)
    cv.ellipse(318, 512, 12, 22, AMBER)
    cv.ellipse(706, 512, 12, 22, AMBER)

    # One glowing amber eye, squinting with pride under a raised brow.
    cv.ellipse(452, 492, 62, 62, (255, 205, 92), 0.45)     # glow
    cv.ellipse_o(452, 492, 46, 46, (255, 248, 230), outline=5)
    cv.ellipse(452, 498, 34, 34, AMBER)
    cv.ellipse(452, 502, 17, 17, (84, 44, 20))
    cv.ellipse(440, 484, 10, 10, FLOUR)
    cv.poly([(404, 466), (500, 452), (500, 486), (404, 496)], FACE)  # lid
    cv.arc(452, 492, 47, 40, math.pi * 1.08, math.pi * 1.92, 7, INK)
    cv.arc(452, 446, 44, 26, math.pi * 1.12, math.pi * 1.88, 9, INK)

    # The other eye squeezed shut in a happy wink.
    cv.arc(586, 486, 38, 30, math.pi * 0.12, math.pi * 0.88, 10, INK)
    cv.arc(586, 440, 36, 22, math.pi * 1.15, math.pi * 1.85, 9, INK)

    # Rosy cheeks, a proud open grin and one brave tooth.
    cv.ellipse(392, 562, 34, 22, PINK, 0.75)
    cv.ellipse(634, 562, 34, 22, PINK, 0.75)
    cv.poly_o([(452, 566), (574, 560), (548, 624), (478, 626)], (122, 52, 40))
    cv.poly([(466, 606), (560, 604), (548, 624), (478, 626)], (214, 104, 96))
    cv.rrect(486, 562, 30, 26, 6, FLOUR)

    # Flour dusted across the face: forehead patch, nose smear, speckles.
    cv.ellipse(430, 412, 62, 26, FLOUR, 0.62)
    cv.ellipse(600, 428, 44, 20, FLOUR, 0.55)
    cv.ellipse(516, 540, 20, 12, FLOUR, 0.9)
    dots.scatter(cv, 512, 500, 150, 128, 80, FLOUR, 0.8, 2.8)

    # A floury handprint slapped on one cheek, from wiping its face.
    cv.ellipse(648, 528, 20, 24, FLOUR, 0.9)
    for f in range(4):
        cv.ellipse(634 + f * 10, 498, 5, 11, FLOUR, 0.9)


def paint_loaf(cv, dots):
    """The board, and the great lopsided loaf sagging off it."""
    # Steam curls drifting off the sides of the fresh crust.
    for x, flip in ((306, 1), (736, -1)):
        cv.arc(x, 176, 20, 34, math.pi * 0.1, math.pi * 1.3, 7, FLOUR, 0.7)
        cv.arc(x + flip * 10, 128, 16, 26, math.pi * 1.05, math.pi * 2.15,
               6, FLOUR, 0.55)

    # Loaf body: overlapping domes, tall and proud on the left and
    # slumping away to the right, so the silhouette itself is lopsided.
    cv.ellipse_o(528, 232, 222, 104, CRUST, grad_to=CRUST_DARK, outline=6)
    cv.ellipse(428, 204, 138, 86, CRUST, grad_to=CRUST_DARK)
    cv.ellipse(494, 208, 196, 88, CRUST_LIGHT, 0.7)
    cv.ellipse(440, 172, 122, 48, (250, 205, 138), 0.8)
    cv.ellipse(668, 262, 84, 58, CRUST_LIGHT, 0.55)

    # Scoring slashes: pale leaf shapes opening along the dome.
    for x, y, tilt in ((400, 196, -22), (492, 170, -10), (584, 184, 2),
                       (660, 222, 14)):
        leaf = [(x - 52, y + tilt), (x - 18, y + tilt * 0.4 - 15),
                (x + 30, y - tilt * 0.6 - 12), (x + 52, y - tilt),
                (x + 18, y - tilt * 0.4 + 13), (x - 30, y + tilt * 0.6 + 12)]
        cv.poly([(px, py + 6) for px, py in leaf], CRUST_DARK)
        cv.poly(leaf, CRUMB)
        cv.line(x - 40, y + tilt * 0.8, x + 40, y - tilt * 0.8, 5,
                (255, 240, 206))

    # Flour dusting on top and crumbs tumbling from the droop.
    cv.ellipse(500, 152, 148, 30, FLOUR, 0.38)
    dots.scatter(cv, 512, 192, 198, 58, 70, FLOUR, 0.7, 3.0)

    # Board in front of the loaf's base, tilted as if the loaf is winning,
    # with the robot's mitten hands gripping its front edge.
    board = [(246, 316), (782, 288), (794, 326), (258, 356)]
    cv.poly_o(board, WOOD_LIGHT, outline=6)
    cv.line(278, 330, 768, 304, 5, WOOD, 0.7)
    cv.ellipse(336, 326, 26, 7, WOOD, 0.8)
    dots.scatter(cv, 520, 314, 242, 11, 40, FLOUR, 0.85, 2.8)
    # The sagging right end escapes in front of the board, drooping down
    # beside the robot's head like a tongue, crumbs and all.
    droop = [(656, 282), (742, 268), (792, 308), (786, 400), (740, 442),
             (702, 402), (688, 332)]
    cv.poly_o(droop, CRUST, outline=6)
    cv.ellipse(740, 356, 38, 56, CRUST_LIGHT, 0.7)
    cv.ellipse(744, 420, 30, 20, CRUMB)
    for hx, hy, hr in ((724, 336, 7), (754, 362, 6), (730, 388, 5)):
        cv.ellipse(hx, hy, hr, hr * 0.8, CRUST_DARK, 0.65)
    dots.scatter(cv, 742, 330, 36, 52, 18, FLOUR, 0.65, 2.6)
    for hx, hy in ((336, 348), (664, 336)):
        cv.ellipse_o(hx, hy, 36, 30, TEAL_LIGHT)
        for f in range(3):
            cv.arc(hx - 18 + f * 18, hy - 12, 9, 12,
                   math.pi * 1.05, math.pi * 1.95, 5, TEAL_DARK)
        dots.scatter(cv, hx, hy, 27, 22, 14, FLOUR, 0.9, 2.8)

    for x, y, r in ((800, 448, 9), (770, 494, 7), (812, 526, 6),
                    (742, 548, 5), (266, 414, 6), (240, 468, 5)):
        cv.ellipse(x, y, r, r * 0.85, CRUST_DARK)
        cv.ellipse(x - r * 0.3, y - r * 0.3, r * 0.45, r * 0.4, CRUMB)
    # Motion ticks where the loaf leans.
    for x, y in ((818, 282), (834, 340), (818, 398)):
        cv.line(x, y, x + 30, y - 8, 8, INK, 0.65)


def paint_clouds(cv):
    """Puffs of flour still hanging in the kitchen air."""
    for cx, cy, rx, ry in ((238, 392, 74, 34), (812, 238, 60, 28),
                           (176, 690, 62, 30), (856, 664, 58, 28)):
        cv.ellipse(cx, cy, rx, ry, FLOUR, 0.5)
        cv.ellipse(cx - rx * 0.4, cy + 8, rx * 0.55, ry * 0.8, FLOUR, 0.45)
        cv.ellipse(cx + rx * 0.42, cy + 6, rx * 0.5, ry * 0.75, FLOUR, 0.45)


def paint_sparkle_dust(cv, dots):
    """Celebration sparkles plus one last dusting over everything."""
    for cx, cy, size in ((196, 168, 26), (838, 140, 30), (884, 520, 22),
                         (132, 540, 20), (706, 116, 18), (318, 120, 16)):
        cv.sparkle(cx, cy, size)
    dots.scatter(cv, 512, 512, 500, 500, 130, FLOUR, 0.35, 2.2)


def downsample(buf):
    """Average each SS x SS block down to one final pixel."""
    out = bytearray(SIZE * SIZE * 3)
    row = W * 3
    for y in range(SIZE):
        top = (y * SS) * row
        dst = y * SIZE * 3
        for x in range(SIZE):
            src = top + x * SS * 3
            for c in range(3):
                total = 0
                for dy in range(SS):
                    base = src + dy * row + c
                    for dx in range(SS):
                        total += buf[base + dx * 3]
                out[dst + x * 3 + c] = total // (SS * SS)
    return bytes(out)


def png_bytes(rgb):
    """Encode raw RGB rows as a PNG with filter 0 on every scanline."""
    raw = bytearray()
    stride = SIZE * 3
    for y in range(SIZE):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(kind, data):
        body = kind + data
        return (struct.pack(">I", len(data)) + body
                + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def render():
    cv = Canvas()
    dots = FlourDust()
    paint_kitchen(cv)
    paint_props(cv, dots)
    paint_robot(cv, dots)
    paint_loaf(cv, dots)
    paint_clouds(cv)
    paint_sparkle_dust(cv, dots)
    return png_bytes(downsample(cv.buf))


def main(argv):
    out_dir = Path(argv[1]) if len(argv) > 1 else Path("/output")
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        out_dir = Path("output")
        out_dir.mkdir(parents=True, exist_ok=True)
    # Clear only the contents; the output folder itself may be a mount.
    for child in out_dir.iterdir():
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()
    staging = out_dir / ".entry.png.tmp"
    staging.write_bytes(render())
    os.chmod(staging, 0o644)
    os.replace(staging, out_dir / "entry.png")
    os.chmod(out_dir / "entry.png", 0o644)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
