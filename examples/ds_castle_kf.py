"""Dark Souls castle, King's Field (FromSoftware, 1994-96) style: build the meshes and render with scene_build.

Low-poly on purpose: 6-8 sided towers, flat-shaded faces (the OBJs carry no vertex normals, so Bryce uses each
face's own normal), a 128-grid terrain and heavy grey-green fog. Run:

    uv run --project ~/bryce-mcp python ~/bryce-mcp/examples/ds_castle_kf.py NAME

Writes ~/BryceAssets/ds_kf_<part>.obj, NAME.br3 and NAME_render.png. Camera is the original ds_castle view.
"""
import math
import sys
from pathlib import Path

import numpy as np

from bryce_mcp.server import asset_dir, scene_build

A = asset_dir()
rng = np.random.default_rng(13)


class M:
    """One material's geometry: vertices plus convex polygons (any winding; Bryce lights both sides)."""

    def __init__(self):
        self.v, self.f = [], []

    def add(self, verts, faces):
        b = len(self.v)
        self.v += [list(map(float, p)) for p in verts]
        self.f += [[b + i for i in f] for f in faces]

    def box(self, x0, y0, z0, x1, y1, z1):
        V = [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), (x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]
        self.add(V, [[0, 1, 2, 3], [4, 7, 6, 5], [0, 4, 5, 1], [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0]])

    def beam(self, p0, p1, w, h):
        """Box from p0 to p1, w wide and h thick."""
        p0, p1 = np.array(p0, float), np.array(p1, float)
        d = (p1 - p0) / np.linalg.norm(p1 - p0)
        side = np.cross(d, [0, 1, 0])
        side = side / np.linalg.norm(side) if np.linalg.norm(side) > 1e-6 else np.array([1.0, 0, 0])
        up = np.cross(side, d)
        c = [p + side * a * w / 2 + up * b * h / 2 for p in (p0, p1) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        self.add(c, [[0, 1, 2, 3], [4, 7, 6, 5], [0, 4, 5, 1], [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0]])

    def wall(self, a, b, y0, y1, t):
        a, b = np.array(a, float), np.array(b, float)
        d = (b - a) / np.linalg.norm(b - a)
        n = np.array([-d[1], d[0]]) * t / 2
        P = [a - n, b - n, b + n, a + n]
        self.add([(p[0], y0, p[1]) for p in P] + [(p[0], y1, p[1]) for p in P],
                 [[0, 1, 2, 3], [4, 7, 6, 5], [0, 4, 5, 1], [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0]])

    def frustum(self, cx, cz, y0, y1, r0, r1, n=8, rot=0.0, tops=None):
        """n-sided column, radius r0 at the bottom and r1 at the top; `tops` gives each top corner its own height."""
        a = [rot + 2 * math.pi * i / n for i in range(n)]
        V = [(cx + r0 * math.cos(t), y0, cz + r0 * math.sin(t)) for t in a]
        V += [(cx + r1 * math.cos(t), (tops[i] if tops else y1), cz + r1 * math.sin(t)) for i, t in enumerate(a)]
        F = [[i, (i + 1) % n, n + (i + 1) % n, n + i] for i in range(n)] + [list(range(n))[::-1]]
        if tops:  # a broken top is not flat: close it with a fan to its centre
            c = len(V)
            V.append((cx, min(tops), cz))
            F += [[n + i, n + (i + 1) % n, c] for i in range(n)]
        else:
            F.append(list(range(n, 2 * n)))
        self.add(V, F)

    def prism(self, cx, cz, y0, y1, r, n=8, rot=0.0):
        self.frustum(cx, cz, y0, y1, r, r, n, rot)

    def cone(self, cx, cz, y0, h, r, n=8, rot=0.0):
        V = [(cx + r * math.cos(rot + 2 * math.pi * i / n), y0, cz + r * math.sin(rot + 2 * math.pi * i / n)) for i in range(n)]
        V.append((cx, y0 + h, cz))
        self.add(V, [[i, n, (i + 1) % n] for i in range(n)] + [list(range(n))[::-1]])

    def gable_z(self, x0, x1, z0, z1, y0, h):
        xm = (x0 + x1) / 2
        V = [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), (xm, y0 + h, z0), (xm, y0 + h, z1)]
        self.add(V, [[3, 2, 1, 0], [0, 4, 1], [3, 2, 5], [0, 3, 5, 4], [1, 4, 5, 2]])


stone, roof, dark, warm, rock, banner, statue = (M() for _ in range(7))
CX, CZ, Y0 = 0.0, 25.0, 38.0


def merlons(m, a, b, y, t, step=2.4, hgt=1.3):
    a, b = np.array(a), np.array(b)
    n = int(np.linalg.norm(b - a) // step)
    for i in range(n):
        m.wall(a + (b - a) * (i + 0.15) / n, a + (b - a) * (i + 0.6) / n, y, y + hgt, t)


def flag(x, z, ytop, length, width, face_z):
    """A hanging banner on a wall facing -Z, with a pointed tail."""
    zb = face_z - 0.25
    banner.box(x - width / 2, ytop - length, zb - 0.12, x + width / 2, ytop, zb)
    tip = ytop - length
    banner.add([(x - width / 2, tip, zb - 0.06), (x + width / 2, tip, zb - 0.06), (x, tip - width * 0.8, zb - 0.06)], [[0, 1, 2]])
    roof.box(x - width / 2 - 0.3, ytop, zb - 0.3, x + width / 2 + 0.3, ytop + 0.3, zb)  # iron rod


# --- inner curtain wall: octagon with the gate gap at the front (-Z)
R, WH = 24, 10
ring = [(CX + R * math.cos(math.radians(-90 + 22.5 + 45 * i)), CZ + R * math.sin(math.radians(-90 + 22.5 + 45 * i))) for i in range(8)]
for i in range(8):
    a, b = np.array(ring[i]), np.array(ring[(i + 1) % 8])
    if i == 7:
        mid, d = (a + b) / 2, (b - a) / np.linalg.norm(b - a)
        for p, q in ((a, mid - d * 5), (mid + d * 5, b)):
            stone.wall(p, q, Y0 - 2, Y0 + WH, 1.8)
            merlons(stone, p, q, Y0 + WH, 1.8)
        continue
    stone.wall(a, b, Y0 - 2, Y0 + WH, 1.8)
    merlons(stone, a, b, Y0 + WH, 1.8)
    # bartizan: a small turret hung on the outside of the wall's middle
    mid = (a + b) / 2
    out = (mid - (CX, CZ)) / np.linalg.norm(mid - (CX, CZ))
    bx, bz = mid + out * 1.6
    stone.frustum(bx, bz, Y0 + WH - 4, Y0 + WH - 1.5, 0.4, 1.4, 6)
    stone.prism(bx, bz, Y0 + WH - 1.5, Y0 + WH + 2.5, 1.4, 6)
    roof.cone(bx, bz, Y0 + WH + 2.5, 4.5, 1.8, 6)
for i, (x, z) in enumerate(ring):
    front = i in (7, 0)
    th = 22 if front else 17 + rng.uniform(-2, 3)
    stone.prism(x, z, Y0 - 3, Y0 + th, 3.3, 8)
    stone.prism(x, z, Y0 + th - 0.6, Y0 + th + 0.6, 3.9, 8)  # corbel ring
    roof.cone(x, z, Y0 + th + 0.6, 12 if front else 9 + rng.uniform(0, 3), 4.1, 8)
    for k in range(3):  # arrow slits
        ang = math.atan2(z - CZ, x - CX) + (k - 1) * 0.7
        dark.box(x + 3.25 * math.cos(ang) - 0.25, Y0 + 4 + k * 3.5, z + 3.25 * math.sin(ang) - 0.25,
                 x + 3.45 * math.cos(ang) + 0.25, Y0 + 6.4 + k * 3.5, z + 3.45 * math.sin(ang) + 0.25)

# --- outer low wall ring on the crag's rim, with squat round towers
R2, N2 = 29.5, 12
ring2 = [(CX + R2 * math.cos(2 * math.pi * i / N2 - math.pi / 2 + math.pi / N2), CZ + R2 * math.sin(2 * math.pi * i / N2 - math.pi / 2 + math.pi / N2)) for i in range(N2)]
for i in range(N2):
    if i == N2 - 1:  # front segment: the bridge comes through here
        continue
    a, b = ring2[i], ring2[(i + 1) % N2]
    stone.wall(a, b, Y0 - 3, Y0 + 4, 1.4)
    merlons(stone, a, b, Y0 + 4, 1.4, 2.2, 1.1)
for i, (x, z) in enumerate(ring2):
    if i % 2 == 0 or i == N2 - 1:
        stone.prism(x, z, Y0 - 4, Y0 + 8, 2.2, 6)
        roof.cone(x, z, Y0 + 8, 4, 2.6, 6)

# --- gatehouse with flanking towers, lit gate behind a portcullis, banners
gz = CZ - R * math.cos(math.radians(22.5))
stone.box(-6, Y0 - 2, gz - 3, 6, Y0 + 15, gz + 4)
merlons(stone, (-6, gz - 3), (6, gz - 3), Y0 + 15, 0.8, 2.0, 1.4)
for sx in (-1, 1):
    stone.prism(sx * 7.4, gz - 1.5, Y0 - 3, Y0 + 21, 2.8, 8)
    stone.prism(sx * 7.4, gz - 1.5, Y0 + 20.4, Y0 + 21.6, 3.3, 8)
    roof.cone(sx * 7.4, gz - 1.5, Y0 + 21.6, 10, 3.5, 8)
warm.box(-2.2, Y0, gz - 3.1, 2.2, Y0 + 7, gz - 2.9)  # firelight inside the gate
for k in range(6):  # portcullis bars
    x = -2.0 + k * 0.8
    dark.box(x - 0.13, Y0, gz - 3.45, x + 0.13, Y0 + 7, gz - 3.2)
for k in range(4):
    y = Y0 + 1.2 + k * 1.7
    dark.box(-2.2, y - 0.12, gz - 3.5, 2.2, y + 0.12, gz - 3.25)
stone.box(-2.9, Y0 + 7, gz - 3.4, 2.9, Y0 + 8.1, gz - 2.9)  # lintel
warm.box(-0.7, Y0 + 10, gz - 3.15, 0.7, Y0 + 12.5, gz - 2.9)
for sx in (-1, 1):
    flag(sx * 3.9, gz, Y0 + 14.3, 7.5, 2.0, gz - 3)

# --- cathedral nave (long axis Z) with aisles, flying buttresses and pinnacles
NZ0, NZ1, NW, NH = CZ - 13, CZ + 16, 6.5, 24
stone.box(-NW, Y0, NZ0, NW, Y0 + NH, NZ1)
roof.gable_z(-NW - 0.6, NW + 0.6, NZ0, NZ1, Y0 + NH, 11)
for side in (-1, 1):
    stone.box(min(side * NW, side * (NW + 5.5)), Y0, NZ0 + 3, max(side * NW, side * (NW + 5.5)), Y0 + 13, NZ1)
    x0, x1 = side * NW, side * (NW + 5.8)
    roof.add([(x0, Y0 + 17, NZ0 + 3), (x1, Y0 + 13, NZ0 + 3), (x0, Y0 + 13, NZ0 + 3), (x0, Y0 + 17, NZ1), (x1, Y0 + 13, NZ1), (x0, Y0 + 13, NZ1)],
             [[0, 1, 2], [3, 5, 4], [0, 3, 4, 1], [1, 4, 5, 2], [2, 5, 3, 0]])
    for k in range(6):
        z = NZ0 + 5 + k * 4.6
        px = side * (NW + 7.5)
        stone.box(px - 1, Y0, z - 0.9, px + 1, Y0 + 18, z + 0.9)
        roof.cone(px, z, Y0 + 18, 4.5, 1.25, 4, math.pi / 4)
        stone.beam((px, Y0 + 16.5, z), (side * NW, Y0 + NH - 3, z), 0.9, 1.3)
        stone.beam((px, Y0 + 12, z), (side * NW, Y0 + NH - 8, z), 0.9, 1.0)
        if k < 5:
            wz = z + 2.3
            m = warm if (k + side) % 4 == 0 else dark
            x = side * (NW + 0.05)
            m.box(min(x, x + side * 0.3), Y0 + 15, wz - 0.6, max(x, x + side * 0.3), Y0 + 22, wz + 0.6)
for k in range(5):  # spirelets on the nave ridge
    z = NZ0 + 2 + k * 6.5
    roof.cone(0, z, Y0 + NH + 9.5, 7, 0.9, 4, math.pi / 4)
# crossing lantern tower over the middle of the nave
LZ = (NZ0 + NZ1) / 2
stone.prism(0, LZ, Y0 + NH + 3, Y0 + NH + 17, 4.2, 8, math.pi / 8)
stone.prism(0, LZ, Y0 + NH + 16.5, Y0 + NH + 17.7, 4.8, 8, math.pi / 8)
roof.cone(0, LZ, Y0 + NH + 17.7, 20, 4.9, 8, math.pi / 8)
for k in range(8):
    a = math.pi / 8 + 2 * math.pi * k / 8 + math.pi / 8
    (warm if k in (4, 5) else dark).box(4.15 * math.cos(a) - 0.4, Y0 + NH + 8, LZ + 4.15 * math.sin(a) - 0.4,
                                         4.3 * math.cos(a) + 0.4, Y0 + NH + 13, LZ + 4.3 * math.sin(a) + 0.4)

# --- west facade twin towers with banners
for sx in (-1, 1):
    x, z = sx * 8.2, NZ0 - 1
    stone.box(x - 3.4, Y0, z - 3.4, x + 3.4, Y0 + 50, z + 3.4)
    stone.box(x - 3.9, Y0 + 50, z - 3.9, x + 3.9, Y0 + 51.2, z + 3.9)
    for cx_, cz_ in ((x - 3.4, z - 3.4), (x + 3.4, z - 3.4), (x - 3.4, z + 3.4), (x + 3.4, z + 3.4)):
        roof.cone(cx_, cz_, Y0 + 51.2, 6, 0.9, 4, math.pi / 4)
    roof.cone(x, z, Y0 + 51.2, 24, 3.6, 4, math.pi / 4)
    for k in range(4):
        (warm if (k == 1 and sx < 0) else dark).box(x - 0.6, Y0 + 16 + k * 8, z - 3.6, x + 0.6, Y0 + 21.5 + k * 8, z - 3.35)
    flag(x, z, Y0 + 48.5, 11, 2.4, z - 3.4)
stone.box(-4.8, Y0, NZ0 - 1.5, 4.8, Y0 + NH, NZ0)
stone.add([(-NW - 0.6, Y0 + NH, NZ0 - 1.5), (NW + 0.6, Y0 + NH, NZ0 - 1.5), (0, Y0 + NH + 11, NZ0 - 1.5),
           (-NW - 0.6, Y0 + NH, NZ0), (NW + 0.6, Y0 + NH, NZ0), (0, Y0 + NH + 11, NZ0)],
          [[0, 2, 1], [3, 4, 5], [0, 3, 5, 2], [1, 2, 5, 4]])
n, rr, cyy = 8, 3.4, Y0 + NH - 5  # rose window, 8 sides
warm.add([(rr * math.cos(2 * math.pi * i / n), cyy + rr * math.sin(2 * math.pi * i / n), NZ0 - 1.7) for i in range(n)] + [(0, cyy, NZ0 - 1.7)],
         [[i, (i + 1) % n, n] for i in range(n)])
dark.box(-1.6, Y0, NZ0 - 1.8, 1.6, Y0 + 8, NZ0 - 1.4)

# --- great rear spire tower with a balcony
TZ = CZ + 21
stone.box(-5, Y0, TZ - 5, 5, Y0 + 62, TZ + 5)
stone.box(-6.2, Y0 + 40, TZ - 6.2, 6.2, Y0 + 41.2, TZ + 6.2)  # balcony
for p, q in (((-6.2, TZ - 6.2), (6.2, TZ - 6.2)), ((6.2, TZ - 6.2), (6.2, TZ + 6.2)), ((-6.2, TZ - 6.2), (-6.2, TZ + 6.2))):
    merlons(stone, p, q, Y0 + 41.2, 0.5, 1.6, 1.0)
for cx_ in (-4, 4):
    stone.beam((cx_, Y0 + 37, TZ - 5), (cx_, Y0 + 40, TZ - 6.2), 0.6, 0.6)
stone.box(-5.8, Y0 + 62, TZ - 5.8, 5.8, Y0 + 63.5, TZ + 5.8)
stone.prism(0, TZ, Y0 + 63.5, Y0 + 78, 4.2, 8, math.pi / 8)
stone.prism(0, TZ, Y0 + 78, Y0 + 79.2, 4.9, 8, math.pi / 8)
for i in range(8):
    a = math.pi / 8 + 2 * math.pi * i / 8
    roof.cone(4.4 * math.cos(a), TZ + 4.4 * math.sin(a), Y0 + 79.2, 7, 0.7, 4)
roof.cone(0, TZ, Y0 + 79.2, 44, 4.3, 8, math.pi / 8)
for k in range(5):
    (warm if k == 3 else dark).box(-0.7, Y0 + 18 + k * 9, TZ - 5.15, 0.7, Y0 + 24 + k * 9, TZ - 4.9)
dark.box(-0.6, Y0 + 66, TZ - 4.35, 0.6, Y0 + 75, TZ - 3.9)
for sx in (-1, 1):  # slim towers at the rear corners of the nave
    stone.prism(sx * 9.5, NZ1 + 1, Y0, Y0 + 38, 2.0, 8)
    roof.cone(sx * 9.5, NZ1 + 1, Y0 + 38, 13, 2.4, 8)

# --- houses in the bailey
for (x0, x1, z0, z1, h) in [(-21, -15, 8, 16, 9), (15, 21, 10, 18, 8), (-20, -14, 30, 38, 10), (14, 20, 28, 36, 11), (-11, -5, 40, 45, 8), (6, 12, 40, 45, 9)]:
    stone.box(x0, Y0, z0, x1, Y0 + h, z1)
    roof.gable_z(x0 - 0.4, x1 + 0.4, z0 - 0.4, z1 + 0.4, Y0 + h, 4.5)
    (warm if rng.random() < 0.35 else dark).box((x0 + x1) / 2 - 0.5, Y0 + h - 5, z0 - 0.15, (x0 + x1) / 2 + 0.5, Y0 + h - 2.5, z0 + 0.05)

# --- bridge: piers, arches (one broken), parapets with gaps, statues and fire bowls
BW, DY, Z0B, Z1B = 3.2, Y0 - 1.5, -175, gz - 3
stone.box(-BW, DY - 1.6, Z0B, BW, DY, Z1B)
gaps = [(-122, -112), (-64, -58)]  # broken parapet stretches (z ranges), left side only


def parapet(x0, x1, za, zb):
    cuts = sorted(g for g in gaps) if x0 < 0 else []
    z = za
    for g0, g1 in cuts:
        if g0 > z:
            stone.box(x0, DY, z, x1, DY + 1.2, g0)
        z = max(z, g1)
    if z < zb:
        stone.box(x0, DY, z, x1, DY + 1.2, zb)


parapet(-BW, -BW + 0.6, Z0B, Z1B)
parapet(BW - 0.6, BW, Z0B, Z1B)
piers = list(np.arange(Z1B - 6, Z0B, -26))
for i, pz in enumerate(piers):
    stone.box(-BW - 0.8, -12, pz - 2.2, BW + 0.8, DY - 1.6, pz + 2.2)
    stone.box(-BW - 1.4, -12, pz - 3, BW + 1.4, 6, pz + 3)
    if i + 1 < len(piers):
        za, zb = pz - 2.2, piers[i + 1] + 2.2
        span, yt = za - zb, DY - 1.6
        spring = yt - span * 0.55
        K = 6  # few segments: a faceted 90s arch
        for k in range(K):
            if i == 3 and 1 <= k <= 3:  # a collapsed arch: the deck hangs over a hole
                continue
            t0, t1 = k / K, (k + 1) / K
            z0_, z1_ = za - span * t0, za - span * t1
            y0_, y1_ = spring + math.sin(math.pi * t0) * span * 0.5, spring + math.sin(math.pi * t1) * span * 0.5
            xa, xb = -BW - 0.4, BW + 0.4
            stone.add([(xa, y0_, z0_), (xa, y1_, z1_), (xa, yt, z1_), (xa, yt, z0_), (xb, y0_, z0_), (xb, y1_, z1_), (xb, yt, z1_), (xb, yt, z0_)],
                      [[0, 1, 2, 3], [4, 7, 6, 5], [0, 4, 5, 1], [2, 6, 7, 3]])
    # a knight statue on each side, over the pier
    for sx in (-1, 1):
        x = sx * (BW - 0.3)
        statue.box(x - 0.8, DY + 1.2, pz - 0.8, x + 0.8, DY + 2.2, pz + 0.8)                     # plinth
        statue.frustum(x, pz, DY + 2.2, DY + 5.0, 0.75, 0.45, 4, math.pi / 4)                    # robe
        statue.box(x - 0.3, DY + 5.0, pz - 0.3, x + 0.3, DY + 5.7, pz + 0.3)                     # helm
        statue.box(x - 0.08 - sx * 0.55, DY + 2.4, pz - 0.75, x + 0.08 - sx * 0.55, DY + 6.2, pz - 0.55)  # greatsword
        statue.box(x - 0.35 - sx * 0.55, DY + 5.3, pz - 0.8, x + 0.35 - sx * 0.55, DY + 5.45, pz - 0.5)  # crossguard
    # a fire bowl halfway to the next pier, alternating sides
    if i + 1 < len(piers):
        bz, sx = pz - 13, (1 if i % 2 else -1)
        x = sx * (BW - 0.3)
        roof.frustum(x, bz, DY + 1.2, DY + 2.4, 0.25, 0.25, 6)
        roof.frustum(x, bz, DY + 2.4, DY + 3.1, 0.35, 0.95, 6)
        warm.cone(x, bz, DY + 3.0, 1.7, 0.7, 5)
# rubble from the broken parapet, lying on the deck
for z, yaw in ((-117, 0.5), (-114, -0.3), (-61, 0.8)):
    stone.beam((-1.6 + math.cos(yaw), DY + 0.35, z + math.sin(yaw)), (-1.6 - math.cos(yaw), DY + 0.35, z - math.sin(yaw)), 0.7, 0.7)
warm.cone(1.5, gz - 8, DY, 1.4, 0.7, 5)  # bonfire before the gate

# --- the crag under the castle: coarse and faceted
nr, nt = 12, 16
ys = np.linspace(-30, Y0, nr)
V = []
for y in ys:
    for j in range(nt):
        a = 2 * math.pi * j / nt
        base = 30 + (Y0 - y) * 0.42
        r = base * (1 + 0.12 * math.sin(3 * a + 1.3) + 0.09 * math.sin(7 * a + y * 0.21)) + rng.normal(0, 1.6)
        V.append((CX + r * math.cos(a), y + (rng.normal(0, 1.2) if y < Y0 - 1 else 0), CZ + r * math.sin(a)))
F = []
for i in range(nr - 1):
    for j in range(nt):
        a, b, c, d = i * nt + j, i * nt + (j + 1) % nt, (i + 1) * nt + (j + 1) % nt, (i + 1) * nt + j
        F += [[a, b, c], [a, c, d]]
top = len(V)
V.append((CX, Y0, CZ))
F += [[(nr - 1) * nt + (j + 1) % nt, (nr - 1) * nt + j, top] for j in range(nt)]
rock.add(V, F)

# --- rock pinnacles out of the mist, some crowned with ruined towers
for (x, z, h, r, ruin) in [(-62, -40, 62, 8, True), (70, -12, 74, 9, True), (-88, 55, 88, 10, True), (98, 78, 66, 9, False),
                           (66, -62, 46, 6, True), (-70, -84, 38, 6, False), (-30, 90, 52, 7, False), (36, 75, 44, 6, False)]:
    segs = 4
    for s in range(segs):
        y0_, y1_ = h * s / segs, h * (s + 1) / segs
        r0, r1 = r * (1 - 0.18 * s), r * (1 - 0.18 * (s + 1))
        jx, jz = rng.normal(0, 1.0, 2)
        rock.frustum(x + jx * s * 0.4, z + jz * s * 0.4, y0_ - 0.5, y1_, r0, r1, 6, rng.uniform(0, 1))
    if ruin:
        tops = [h + 9 + rng.uniform(-5, 5) for _ in range(6)]
        stone.frustum(x, z, h - 1, 0, 3.4, 3.1, 6, 0.3, tops=tops)
        dark.box(x - 0.5, h + 3, z - 3.25, x + 0.5, h + 6, z - 3.0)
    else:
        rock.cone(x, z, h, 9 + rng.uniform(0, 8), r * 0.3, 5)
# loose boulders at the crag's foot
for _ in range(10):
    a = rng.uniform(0, 2 * math.pi)
    rad = rng.uniform(40, 52)
    x, z = CX + rad * math.cos(a), CZ + rad * math.sin(a)
    rock.cone(x, z, -4, rng.uniform(10, 24), rng.uniform(3, 6), 5, rng.uniform(0, 1))


# --- write flat-shaded OBJs (no vn lines) and the scene
COLS = {"stone": (0.47, 0.45, 0.40), "roof": (0.15, 0.15, 0.17), "dark": (0.02, 0.02, 0.025), "warm": (1.0, 0.55, 0.18),
        "rock": (0.30, 0.29, 0.27), "banner": (0.40, 0.06, 0.05), "statue": (0.34, 0.36, 0.32)}
PARTS = {"stone": stone, "roof": roof, "dark": dark, "warm": warm, "rock": rock, "banner": banner, "statue": statue}


def write_flat(name, m, color):
    v = np.array(m.v)
    tris = []
    for f in m.f:
        for i in range(1, len(f) - 1):
            t = (f[0], f[i], f[i + 1])
            if np.linalg.norm(np.cross(v[t[1]] - v[t[0]], v[t[2]] - v[t[0]])) > 1e-4:
                tris.append(t)
    used = sorted({i for t in tris for i in t})
    remap = {o: k for k, o in enumerate(used)}
    obj, mtl = A / f"ds_kf_{name}.obj", A / f"ds_kf_{name}.mtl"
    mtl.write_text(f"newmtl ds_kf_{name}\nKd {color[0]:.4f} {color[1]:.4f} {color[2]:.4f}\nKa 0 0 0\nKs 0 0 0\nNs 1\nillum 1\n")
    with obj.open("w") as fh:
        fh.write(f"# ds_castle_kf: flat shaded\nmtllib {mtl.name}\no ds_kf_{name}\n")
        np.savetxt(fh, v[used], fmt="v %.4f %.4f %.4f")
        fh.write(f"usemtl ds_kf_{name}\ns off\n")
        np.savetxt(fh, np.array([[remap[i] + 1 for i in t] for t in tris]), fmt="f %d %d %d")
    vv = v[used]
    print(f"{name}: {len(vv)} verts, {len(tris)} tris")
    return [round(float(x), 3) for x in vv.max(0) - vv.min(0)]


def main(name):
    objects = [{"type": "terrain", "name": "Gorge Mountains", "heightmap": "ds_gorge_height.png", "resolution": 128,
                "position": [0, 90, 0], "size": [640, 200, 640], "color": [0.25, 0.25, 0.23]}]
    for part, label in [("rock", "Crag"), ("stone", "Castle Stone"), ("roof", "Castle Roofs"), ("dark", "Dark Openings"),
                        ("warm", "Firelight"), ("banner", "Banners"), ("statue", "Statues")]:
        size = write_flat(part, PARTS[part], COLS[part])
        objects.append({"type": "mesh", "name": label, "obj": f"ds_kf_{part}.obj", "position": [0, 0, 0], "size": size,
                        "color": list(COLS[part])})
    objects += [{"type": "clouds", "name": "Abyss Mist", "position": [0, 14, 0], "size": [1200, 0, 1200]},
                {"type": "clouds", "name": "Storm Ceiling", "position": [0, 235, 0], "size": [3000, 0, 3000]}]
    spec = {"sky": {"base_rgb": [0.07, 0.08, 0.09], "horizon_rgb": [0.40, 0.41, 0.37], "haze": 0.75, "cloud_cover": 85,
                    "fog": {"amount": 0.24, "thickness": 0.5, "rgb": [0.30, 0.33, 0.31]},
                    "sun": {"azimuth_deg": 205, "elevation_deg": 24}},
            "camera": {"position": [28, 84, -215], "look_at": [0, 76, 15], "fov_deg": 52},
            "objects": objects}
    for line in scene_build(spec, name=name, render=True, render_timeout=480):
        if isinstance(line, str):
            print(line)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "ds_castle_kf")
