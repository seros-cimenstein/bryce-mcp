"""Open-air mall atrium (reference photo ~/Downloads/WhatsApp Image 2026-11-29 at 10.18.42.jpeg), for Bryce 3.0.

Layout is taken straight from the photo: every key point is a pixel in the 1568x1544 reference, cast from the
camera onto the floor height it stands on (`at`). So the geometry lines up with the photo by construction, and moving
a feature means editing its pixel, not guessing metres. Run:

    uv run --project ~/bryce-mcp python ~/bryce-mcp/examples/mall_atrium.py NAME

Writes ~/BryceAssets/atr_<part>.obj, NAME.br3 and NAME_render.png.
"""
import math
import sys

import numpy as np

from bryce_mcp.server import asset_dir, scene_build

A = asset_dir()
rng = np.random.default_rng(29)
S = 3.0  # Bryce units per metre

# --- camera, and casting photo pixels onto the scene
PW, PH = 1568, 1544
H, PITCH, VFOV = 12.0, 50.0, 50.0
T = math.tan(math.radians(VFOV / 2))
_th = math.radians(PITCH)
FWD = np.array([0.0, -math.sin(_th), math.cos(_th)])
UPV = np.array([0.0, math.cos(_th), math.sin(_th)])
CAM = np.array([0.0, H, 0.0])
UP = np.array([0.0, 1.0, 0.0])


def at(px, py, h):
    """Plan point (x, z) where photo pixel (px, py) meets the horizontal plane y = h."""
    d = FWD + (2 * px / PW - 1) * T * PW / PH * np.array([1.0, 0, 0]) + (1 - 2 * py / PH) * T * UPV
    t = (h - H) / d[1]
    p = CAM + t * d
    return (float(p[0]), float(p[2]))


def at3(px, py, h):
    x, z = at(px, py, h)
    return np.array([x, h, z])


def pts(lst, h):
    return [at(x, y, h) for x, y in lst]


def unit(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


# --- geometry
class M:
    """Vertices, normals and polygons of one material. A polygon without normals is flat shaded."""

    def __init__(self):
        self.v, self.n, self.f = [], [], []

    def poly(self, P, N=None):
        b = len(self.v)
        self.v += [tuple(map(float, p)) for p in P]
        if N is None:
            self.f.append((list(range(b, b + len(P))), None))
        else:
            nb = len(self.n)
            self.n += [tuple(unit(n)) for n in N]
            self.f.append((list(range(b, b + len(P))), list(range(nb, nb + len(P)))))

    def box(self, x0, y0, z0, x1, y1, z1):
        c = [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), (x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]
        for f in ([0, 1, 2, 3], [4, 7, 6, 5], [0, 4, 5, 1], [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0]):
            self.poly([c[i] for i in f])

    def beam(self, p0, p1, w, h):
        p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
        d = unit(p1 - p0)
        side = np.cross(d, UP)
        side = unit(side) if np.linalg.norm(side) > 1e-6 else np.array([1.0, 0, 0])
        up = np.cross(side, d)
        c = [p + side * a * w / 2 + up * b * h / 2 for p in (p0, p1) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        for f in ([0, 1, 2, 3], [4, 7, 6, 5], [0, 4, 5, 1], [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0]):
            self.poly([c[i] for i in f])

    def tube(self, path, radii, n=7):
        """Smooth tube through 3D points, one radius per point."""
        path = [np.asarray(p, float) for p in path]
        rings = []
        for i, p in enumerate(path):
            d = unit(path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)])
            a = unit(np.cross(d, [0.3, 1, 0.2]))
            b = np.cross(d, a)
            rings.append([(p + radii[i] * (math.cos(t) * a + math.sin(t) * b), math.cos(t) * a + math.sin(t) * b)
                          for t in np.linspace(0, 2 * math.pi, n, endpoint=False)])
        for r0, r1 in zip(rings, rings[1:]):
            for k in range(n):
                q = [r0[k], r0[(k + 1) % n], r1[(k + 1) % n], r1[k]]
                self.poly([e[0] for e in q], [e[1] for e in q])


def triangulate(P):
    """Ear clipping of a simple plan polygon [(x, z)...] -> index triples."""
    P = [np.asarray(p, float) for p in P]
    idx = list(range(len(P)))
    area = sum(P[i][0] * P[(i + 1) % len(P)][1] - P[(i + 1) % len(P)][0] * P[i][1] for i in range(len(P)))
    if area < 0:
        idx.reverse()

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    tris = []
    while len(idx) > 3:
        for k in range(len(idx)):
            a, b, c = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            if cross(P[a], P[b], P[c]) <= 1e-9:
                continue
            if any(cross(P[a], P[b], P[j]) >= 0 and cross(P[b], P[c], P[j]) >= 0 and cross(P[c], P[a], P[j]) >= 0
                   for j in idx if j not in (a, b, c)):
                continue
            tris.append((a, b, c))
            idx.pop(k)
            break
        else:
            tris.append((idx[-1], idx[0], idx[1]))
            idx.pop(0)
    tris.append(tuple(idx))
    return tris


def slab(m, plan, y0, y1):
    for t in triangulate(plan):
        m.poly([(plan[i][0], y1, plan[i][1]) for i in t], [UP] * 3)
        m.poly([(plan[i][0], y0, plan[i][1]) for i in t], [-UP] * 3)
    for i in range(len(plan)):
        a, b = plan[i], plan[(i + 1) % len(plan)]
        m.poly([(a[0], y0, a[1]), (b[0], y0, b[1]), (b[0], y1, b[1]), (a[0], y1, a[1])])


def _profile_normals(prof, closed, smooth_deg):
    """Per profile edge, the (start, end) 2D normals: averaged with the neighbour edge where the bend is gentle."""
    k = len(prof)
    edges = [(prof[i], prof[(i + 1) % k]) for i in range(k if closed else k - 1)]
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in edges) if closed else 1.0
    sgn = 1.0 if area >= 0 else -1.0
    en = [unit((sgn * (b[1] - a[1]), -sgn * (b[0] - a[0]))) for a, b in edges]
    cos_lim = math.cos(math.radians(smooth_deg))
    out = []
    for i in range(len(edges)):
        prev = en[i - 1] if (closed or i > 0) else None
        nxt = en[(i + 1) % len(edges)] if (closed or i < len(edges) - 1) else None
        s = unit(en[i] + prev) if prev is not None and np.dot(prev, en[i]) > cos_lim else en[i]
        e = unit(en[i] + nxt) if nxt is not None and np.dot(nxt, en[i]) > cos_lim else en[i]
        out.append((s, e))
    return edges, out


def sweep(m, line, h, prof, side=1.0, smooth_deg=40):
    """Sweep a closed (o, dy) profile along a plan polyline at height h; o > 0 points to the travel direction's right
    (side=1) or left (side=-1). Mitred corners, hard edges at corners, smooth across gentle profile bends."""
    L = [np.asarray(p, float) for p in line]
    segn = []
    for a, b in zip(L, L[1:]):
        d = unit(b - a)
        segn.append(side * np.array([d[1], -d[0]]))
    miter = []
    for i in range(len(L)):
        if i == 0:
            miter.append(segn[0])
        elif i == len(L) - 1:
            miter.append(segn[-1])
        else:
            s = segn[i - 1] + segn[i]
            m_ = s / max(0.35, 1 + float(np.dot(segn[i - 1], segn[i])))
            miter.append(m_)
    edges, nrm = _profile_normals(prof, True, smooth_deg)
    for i in range(len(L) - 1):
        n3 = np.array([segn[i][0], 0, segn[i][1]])

        def P(j, o, dy):
            q = L[j] + o * miter[j]
            return (q[0], h + dy, q[1])

        for (a, b), (na, nb) in zip(edges, nrm):
            m.poly([P(i, *a), P(i + 1, *a), P(i + 1, *b), P(i, *b)],
                   [na[0] * n3 + na[1] * UP, na[0] * n3 + na[1] * UP, nb[0] * n3 + nb[1] * UP, nb[0] * n3 + nb[1] * UP])
    for j in (0, len(L) - 1):
        m.poly([(L[j][0] + o * miter[j][0], h + dy, L[j][1] + o * miter[j][1]) for o, dy in prof])


def revolve(m, cx, cz, y0, prof, n=48, closed=False, smooth_deg=40):
    """Revolve an (r, y) profile around the vertical axis at (cx, y0, cz)."""
    edges, nrm = _profile_normals(prof, closed, smooth_deg)
    ang = [2 * math.pi * k / n for k in range(n + 1)]
    for (a, b), (na, nb) in zip(edges, nrm):
        for k in range(n):
            c0, s0, c1, s1 = math.cos(ang[k]), math.sin(ang[k]), math.cos(ang[k + 1]), math.sin(ang[k + 1])
            m.poly([(cx + a[0] * c0, y0 + a[1], cz + a[0] * s0), (cx + a[0] * c1, y0 + a[1], cz + a[0] * s1),
                    (cx + b[0] * c1, y0 + b[1], cz + b[0] * s1), (cx + b[0] * c0, y0 + b[1], cz + b[0] * s0)],
                   [(na[0] * c0, na[1], na[0] * s0), (na[0] * c1, na[1], na[0] * s1),
                    (nb[0] * c1, nb[1], nb[0] * s1), (nb[0] * c0, nb[1], nb[0] * s0)])


def disc(m, cx, cz, y, r, n=40):
    m.poly([(cx + r * math.cos(2 * math.pi * k / n), y, cz + r * math.sin(2 * math.pi * k / n)) for k in range(n)],
           [UP] * n)


def offset_line(line, d, side=1.0):
    """Plan polyline moved d to the travel direction's right (side=1)."""
    L = [np.asarray(p, float) for p in line]
    out = []
    for i in range(len(L)):
        ns = []
        if i > 0:
            t = unit(L[i] - L[i - 1]); ns.append(side * np.array([t[1], -t[0]]))
        if i < len(L) - 1:
            t = unit(L[i + 1] - L[i]); ns.append(side * np.array([t[1], -t[0]]))
        s = ns[0] + ns[-1]
        out.append(tuple(L[i] + d * s / max(0.35, 1 + float(np.dot(ns[0], ns[-1])))))
    return out


white, floor, lower, dark, glass, steel, water, soil, leaf, leafdark, fern, trunk, flower, sign, mist = (M() for _ in range(15))


def railing(line, h, side=1.0, inset=0.12, height=1.1, handrail=False, pitch=1.4):
    """Frameless glass balustrade on a plan polyline with steel posts/clamps; inset towards the void side."""
    L = offset_line(line, inset, side)
    for a, b in zip(L, L[1:]):
        a, b = np.asarray(a), np.asarray(b)
        n = max(1, int(round(np.linalg.norm(b - a) / pitch)))
        for k in range(n):
            p, q = a + (b - a) * (k + 0.03) / n, a + (b - a) * (k + 0.97) / n
            d = unit(q - p)
            nn = np.array([d[1], -d[0]]) * 0.015
            c = [p - nn, q - nn, q + nn, p + nn]
            V = [(x, h + 0.06, z) for x, z in c] + [(x, h + height, z) for x, z in c]
            for f in ([0, 1, 2, 3], [4, 7, 6, 5], [0, 4, 5, 1], [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0]):
                glass.poly([V[i] for i in f])
            post = a + (b - a) * k / n
            top = h + (height + 0.08 if handrail else 0.75)
            steel.box(post[0] - 0.035, h, post[1] - 0.035, post[0] + 0.035, top, post[1] + 0.035)
    if handrail:
        for a, b in zip(L, L[1:]):
            steel.beam((a[0], h + height + 0.1, a[1]), (b[0], h + height + 0.1, b[1]), 0.06, 0.06)


# --- plants
def leaf_blade(m, base, direction, length, width, droop=0.35, fold=0.25, seg=7, taper=0.75):
    """Banana / heliconia style blade: arched spine, two halves folded up into a shallow V."""
    d = unit(direction)
    side = np.cross(d, UP)
    side = unit(side) if np.linalg.norm(side) > 1e-6 else np.array([1.0, 0, 0])
    spine, tang = [], []
    for k in range(seg + 1):
        t = k / seg
        spine.append(np.asarray(base, float) + d * length * t - UP * droop * length * t * t)
        tang.append(unit(d - UP * 2 * droop * t))
    for k in range(seg):
        t0, t1 = k / seg, (k + 1) / seg
        w0 = width * math.sin(math.pi * (0.06 + 0.9 * t0)) ** taper
        w1 = width * math.sin(math.pi * (0.06 + 0.9 * t1)) ** taper
        for sgn in (-1, 1):
            n0 = unit(np.cross(tang[k], side) * (-1 if np.cross(tang[k], side)[1] < 0 else 1))
            n1 = unit(np.cross(tang[k + 1], side) * (-1 if np.cross(tang[k + 1], side)[1] < 0 else 1))
            e0 = spine[k] + sgn * side * w0 + n0 * fold * w0
            e1 = spine[k + 1] + sgn * side * w1 + n1 * fold * w1
            hn0, hn1 = unit(n0 - sgn * side * fold * 1.5), unit(n1 - sgn * side * fold * 1.5)
            m.poly([spine[k], spine[k + 1], e1, e0], [n0, n1, hn1, hn0])


def banana(m, cx, cz, y, n, height, blade, seed_rot=0.0):
    for i in range(n):
        az = seed_rot + 2 * math.pi * i / n + rng.uniform(-0.3, 0.3)
        hgt = height * rng.uniform(0.55, 1.0)
        top = np.array([cx + math.cos(az) * 0.25 * hgt, y + hgt, cz + math.sin(az) * 0.25 * hgt])
        m.tube([(cx, y, cz), (cx + math.cos(az) * 0.1, y + hgt * 0.5, cz + math.sin(az) * 0.1), top], [0.05, 0.04, 0.03], 5)
        dirv = np.array([math.cos(az), rng.uniform(0.25, 0.9), math.sin(az)])
        L = blade * rng.uniform(0.7, 1.1)
        leaf_blade(m, top, dirv, L, L * 0.2, droop=rng.uniform(0.2, 0.55), fold=0.3)


def bush(m, c, r, count, size, up_bias=0.5):
    """Leafy mass: small leaves near an ellipsoid shell, normals pointing out of the mass so it shades like a crown."""
    c = np.asarray(c, float)
    r = np.asarray(r, float)
    for _ in range(count):
        u = unit(rng.normal(size=3) + np.array([0, up_bias, 0]))
        p = c + r * u * rng.uniform(0.72, 1.0)
        nl = unit(u + rng.normal(size=3) * 0.5)
        a = unit(np.cross(nl, rng.normal(size=3)))
        b = np.cross(nl, a)
        s = size * rng.uniform(0.7, 1.3)
        q = [p + a * s, p + b * s * 0.45, p - a * s, p - b * s * 0.45]
        sh = unit(u * 0.75 + UP * 0.35)
        m.poly(q, [sh] * 4)


def frond(m, base, az, length, rise=0.25, droop=0.55, pinnae=26, pin_len=0.55):
    """Tree-fern frond: arched rachis with paired narrow pinnae angled forward."""
    base = np.asarray(base, float)
    dh = np.array([math.cos(az), 0, math.sin(az)])
    side = np.cross(dh, UP)

    def P(t):
        return base + dh * length * t + UP * length * (rise * t - droop * t * t)

    rach = [P(k / 12) for k in range(13)]
    m.tube(rach, [0.025] * 13, 4)
    for k in range(1, pinnae + 1):
        t = k / (pinnae + 1)
        p = P(t)
        tg = unit(P(min(1, t + 0.01)) - P(max(0, t - 0.01)))
        l = pin_len * math.sin(math.pi * (0.15 + 0.85 * t)) ** 0.6 * (1.15 - 0.4 * t)
        for sgn in (-1, 1):
            d = unit(sgn * side * 0.85 + tg * 0.55 - UP * 0.25)
            nrm = unit(np.cross(d, tg) * sgn)
            if nrm[1] < 0:
                nrm = -nrm
            w = 0.045 + 0.03 * (1 - t)
            a, b = p, p + d * l
            sw = unit(np.cross(nrm, d)) * w
            m.poly([a + sw * 0.3, a + d * l * 0.15 + sw, b, a + d * l * 0.15 - sw, a - sw * 0.3], [nrm] * 5)


def tree_fern(m, top, n, length, rise=0.2):
    for i in range(n):
        az = 2 * math.pi * i / n + rng.uniform(-0.15, 0.15)
        frond(m, top, az, length * rng.uniform(0.8, 1.08), rise=rise + rng.uniform(-0.1, 0.2), droop=rng.uniform(0.45, 0.75))


# =====================================================================================================================
# Layout, in reference-photo pixels.
L0, L1, L2 = 0.0, -5.0, -10.0
# glass line of the left floor's zigzag edge, bottom (near) -> top (far)
LEFT_EDGE = [(577, 1560), (600, 923), (723, 800), (623, 615), (692, 460), (630, 320), (700, 225)]
# glass line of the right floor's edge, top (far) -> bottom (near)
RIGHT_EDGE = [(831, 253), (1161, 369), (1207, 399), (1499, 614), (1535, 700), (1575, 1200), (1610, 1600)]
ZNEAR, XMAX, ZFAR = 0.6, 45.0, 80.0

left = pts(LEFT_EDGE, L0)
right = pts(RIGHT_EDGE, L0)
left = [(left[0][0], ZNEAR)] + left
right = right + [(right[-1][0], ZNEAR)]
edge_line = left + right  # one open polyline round the void, void on the travel direction's right
floor_plan = [(-XMAX, ZNEAR), (-XMAX, ZFAR), (XMAX, ZFAR), (XMAX, ZNEAR)] + edge_line[::-1]
slab(floor, floor_plan, L0 - 0.3, L0)

# white bullnose fascia: slim on the left zigzag, deep and raked on the right
THIN = [(0, 0), (0.55, 0), (0.85, -0.2), (1.0, -0.6), (0.95, -1.05), (0.7, -1.35), (0, -1.35)]
DEEP = [(0, 0), (0.7, 0), (1.15, -0.4), (1.3, -1.2), (1.05, -2.2), (0.6, -2.6), (0, -2.6)]
sweep(white, left, L0, THIN, side=1.0)
sweep(white, right, L0, DEEP, side=1.0)
sweep(white, [left[-1], right[0]], L0, DEEP, side=1.0)
railing(left, L0, side=1.0, inset=0.1)
railing(right, L0, side=1.0, inset=0.1, handrail=True)
railing([left[-1], right[0]], L0, side=1.0, inset=0.1, handrail=True)
# dark interior walls under the slabs (shop fronts of the levels below)
for line in (left, right, [left[-1], right[0]]):
    wl = offset_line(line, -3.5, 1.0)
    for a, b in zip(wl, wl[1:]):
        dark.poly([(a[0], L2, a[1]), (b[0], L2, b[1]), (b[0], L0 - 0.3, b[1]), (a[0], L0 - 0.3, a[1])])

# level -1: diagonal walkway, cross walkway and floor seen through the void
S1 = [(815, 584), (1050, 752), (800, 752), (790, 906), (1307, 921), (1414, 983), (1445, 1075), (1600, 1100),
      (1650, 600), (900, 430), (815, 538)]
s1 = pts(S1, L1)
slab(lower, s1, L1 - 0.3, L1)
s1_edge = s1[:8]
sweep(white, s1_edge[::-1], L1, THIN, side=-1.0)
railing(s1_edge[::-1], L1, side=-1.0, inset=0.1, handrail=True)
# level -2: floor of the deep part
slab(lower, [(-XMAX, ZNEAR), (-XMAX, ZFAR), (XMAX, ZFAR), (XMAX, ZNEAR)], L2 - 0.3, L2)
wl = offset_line(s1_edge, 3.0, -1.0)
for a, b in zip(wl, wl[1:]):
    dark.poly([(a[0], L2, a[1]), (b[0], L2, b[1]), (b[0], L1 - 0.3, b[1]), (a[0], L1 - 0.3, a[1])])

# upper level (+1) slabs framing the top of the picture
TOP_RIGHT = [(520, -30), (850, 18), (1445, 60), (1500, 150), (1620, 260)]
tr = pts(TOP_RIGHT, 5.0)
slab(white, tr + [(XMAX, ZFAR), (tr[0][0], ZFAR)], 4.2, 5.0)
railing(tr, 5.0, side=1.0, inset=-0.15)
TOP_LEFT = [(-60, 200), (0, 154), (100, 95), (200, 46), (320, 0), (420, -40)]
tl = pts(TOP_LEFT, 5.0)
slab(white, tl + [(tl[-1][0], ZFAR), (-XMAX, ZFAR), (-XMAX, tl[0][1])], 4.2, 5.0)
railing(tl, 5.0, side=1.0, inset=-0.15)
# shop fronts under them
for line in ([(1153, 292), (1568, 400), (1700, 440)], [(860, 225), (1153, 292)]):
    fl = pts(line, L0)
    for a, b in zip(fl, fl[1:]):
        dark.poly([(a[0], L0, a[1]), (b[0], L0, b[1]), (b[0], 4.2, b[1]), (a[0], 4.2, a[1])])
lf = pts([(-80, 420), (40, 380), (60, 170)], L0)
for a, b in zip(lf, lf[1:]):
    dark.poly([(a[0], L0, a[1]), (b[0], L0, b[1]), (b[0], 4.2, b[1]), (a[0], 4.2, a[1])])
# kiosk with the green poster at the far end of the left floor
kx0, kz0 = at(592, 285, L0)
kx1, kz1 = at(800, 260, L0)
dark.box(kx0, L0, kz0, kx1, 3.0, kz0 + 2.5)
gx0, _ = at(665, 200, 2.0)
gx1, _ = at(830, 200, 2.0)
sign.box(gx0, 1.0, kz0 - 0.05, gx1, 2.6, kz0)

# water channel with a low curb, fountain column
WATER = [(160, 530), (200, 470), (300, 400), (420, 350), (560, 334), (640, 326), (650, 372), (672, 450), (610, 590),
         (650, 690), (690, 765), (640, 800), (520, 770), (460, 700), (330, 640), (250, 600)]
wa = pts(WATER, L0)
slab(water, wa, L0 - 0.1, L0 + 0.04)
sweep(white, wa + [wa[0]], L0, [(0, 0.3), (0.3, 0.3), (0.3, -0.05), (0, -0.05)], side=-1.0)
cx, cz = at(365, 470, L0)
rx, _ = at(415, 470, L0)
col_r = abs(rx - cx)
revolve(white, cx, cz, L0, [(col_r, 0.0), (col_r, 16.0)], n=40)
revolve(mist, cx, cz, L0, [(col_r + 0.18, 0.0), (col_r + 0.08, 3.2)], n=40)

# planters
def planter(c_px, l_px, r_px, h, wall=0.22):
    a, b = np.array(at(*l_px, h)), np.array(at(*r_px, h))
    c = (a + b) / 2 if c_px is None else np.array(at(*c_px, h))
    R = np.linalg.norm(b - a) / 2
    revolve(white, c[0], c[1], L0, [(R - wall, h - 0.25), (R - wall, h - 0.05), (R - wall + 0.06, h), (R - 0.06, h),
                                     (R, h - 0.06), (R, 0.0)], n=56)
    disc(soil, c[0], c[1], L0 + h - 0.2, R - wall + 0.01, 40)
    return c, R


p1c, p1r = planter(None, (415, 308), (592, 300), 0.55)
p2c, p2r = planter(None, (200, 923), (505, 862), 0.75)
p3c, p3r = planter((-40, 1180), (-300, 1250), (310, 1250), 0.8)

# planting
banana(leaf, p2c[0], p2c[1], 0.55, 11, 1.5, 1.6)
bush(leafdark, (p2c[0] - 0.6, 1.0, p2c[1] + 0.2), (1.1, 0.5, 1.0), 260, 0.16)
banana(leaf, p3c[0] + 1.2, p3c[1] - 0.6, 0.6, 9, 1.4, 1.5, 0.4)
bush(leafdark, (p3c[0] + 0.3, 1.0, p3c[1] - 1.6), (1.4, 0.45, 0.9), 300, 0.14)
bush(flower, (p3c[0] + 0.3, 1.25, p3c[1] - 1.6), (1.2, 0.3, 0.8), 70, 0.07)
gx, gz = at(80, 860, 2.6)
bush(leafdark, (gx, 2.6, gz), (1.7, 1.4, 1.6), 900, 0.15)
trunk.tube([(gx, 0, gz), (gx, 1.4, gz)], [0.12, 0.09], 6)
banana(leaf, p1c[0], p1c[1], 0.4, 8, 1.2, 1.1)
bush(leafdark, (p1c[0] + 0.3, 0.9, p1c[1]), (0.9, 0.45, 0.6), 220, 0.13)
bx, bz = at(520, 80, 4.5)
bush(leafdark, (bx, 4.5, bz), (2.0, 1.6, 1.6), 900, 0.18)
trunk.tube([(bx, 0, bz), (bx, 3.2, bz)], [0.15, 0.12], 6)

# frangipani-like tree beside the column, rooted at the curb
tpath = [at3(265, 470, 0.3), at3(245, 400, 1.4), at3(222, 335, 2.5), at3(190, 270, 3.5)]
trunk.tube(tpath, [0.13, 0.11, 0.09, 0.07], 7)
for end, r in (((130, 160), 1.0), ((250, 140), 0.95), ((330, 70), 1.0), ((120, 240), 0.8), ((210, 210), 0.8)):
    e = at3(end[0], end[1], 4.6)
    trunk.tube([tpath[-1], (tpath[-1] + e) / 2 + UP * 0.2, e], [0.06, 0.045, 0.03], 5)
    bush(leafdark, e + UP * 0.15, (r, r * 0.55, r), 330, 0.15)
    bush(flower, e + UP * 0.35, (r * 0.8, r * 0.4, r * 0.8), 14, 0.08, up_bias=2.0)

# trees in the void
for (px, py, hc, r) in ((790, 640, L1 - 0.5, 1.2), (850, 720, L1 - 0.2, 1.3), (760, 730, L1 - 1.0, 1.0)):
    p = at3(px, py, hc)
    bush(leafdark, p, (r, r * 0.8, r), 420, 0.16)
    trunk.tube([(p[0], L2, p[2]), p], [0.12, 0.08], 6)
p = at3(995, 890, -2.2)
bush(leaf, p, (1.7, 1.3, 1.6), 1000, 0.16)
trunk.tube([(p[0], L2, p[2]), p], [0.16, 0.1], 6)

# tree ferns: the big one in front and the one at the far end of the left floor
ft = at3(1046, 1352, 1.2)
trunk.tube([(ft[0], L2, ft[2]), ft - UP * 0.1], [0.22, 0.17], 8)
tree_fern(fern, ft, 17, 4.6, rise=0.25)
ff = at3(760, 210, 3.0)
trunk.tube([(ff[0], L0, ff[2]), ff], [0.12, 0.1], 6)
tree_fern(fern, ff, 13, 2.8, rise=0.3)


# --- write OBJs and the scene
COLS = {"white": (0.86, 0.87, 0.84), "floor": (0.6, 0.62, 0.6), "lower": (0.42, 0.44, 0.43), "dark": (0.05, 0.07, 0.07),
        "glass": (0.72, 0.85, 0.8), "steel": (0.68, 0.7, 0.69), "water": (0.12, 0.17, 0.15), "soil": (0.16, 0.14, 0.11),
        "leaf": (0.22, 0.46, 0.15), "leafdark": (0.12, 0.29, 0.11), "fern": (0.2, 0.47, 0.13), "trunk": (0.33, 0.28, 0.22),
        "flower": (0.78, 0.16, 0.1), "sign": (0.5, 0.76, 0.2), "mist": (0.9, 0.93, 0.92)}
OPTICS = {"glass": {"transparency": 0.82, "reflection": 0.12, "specular": 0.4},
          "water": {"reflection": 0.35, "specular": 0.5},
          "steel": {"specular": 0.6, "reflection": 0.2},
          "mist": {"transparency": 0.7},
          "dark": {"reflection": 0.15}}
PARTS = {"white": white, "floor": floor, "lower": lower, "dark": dark, "glass": glass, "steel": steel, "water": water,
         "soil": soil, "leaf": leaf, "leafdark": leafdark, "fern": fern, "trunk": trunk, "flower": flower, "sign": sign,
         "mist": mist}


def write_part(name, m, color):
    V = np.array(m.v) * S
    lines_f = []
    used_n = len(m.n) > 0
    for vi, ni in m.f:
        for k in range(1, len(vi) - 1):
            t = (0, k, k + 1)
            a, b, c = (V[vi[j]] for j in t)
            if np.linalg.norm(np.cross(b - a, c - a)) < 1e-7:
                continue
            if ni is None:
                lines_f.append("f " + " ".join(str(vi[j] + 1) for j in t))
            else:
                lines_f.append("f " + " ".join(f"{vi[j] + 1}//{ni[j] + 1}" for j in t))
    obj, mtl = A / f"atr_{name}.obj", A / f"atr_{name}.mtl"
    mtl.write_text(f"newmtl atr_{name}\nKd {color[0]:.4f} {color[1]:.4f} {color[2]:.4f}\nKa 0 0 0\nKs 0 0 0\nNs 1\nillum 1\n")
    with obj.open("w") as fh:
        fh.write(f"# mall_atrium\nmtllib {mtl.name}\no atr_{name}\n")
        np.savetxt(fh, V, fmt="v %.4f %.4f %.4f")
        if used_n:
            np.savetxt(fh, np.array(m.n), fmt="vn %.4f %.4f %.4f")
        fh.write(f"usemtl atr_{name}\n")
        fh.write("\n".join(lines_f) + "\n")
    print(f"{name}: {len(V)} verts, {len(lines_f)} tris")
    return [round(float(x), 3) for x in V.max(0) - V.min(0)]


def main(name):
    objects = []
    for part, m in PARTS.items():
        if not m.f:
            continue
        size = write_part(part, m, COLS[part])
        o = {"type": "mesh", "name": f"Atrium {part}", "obj": f"atr_{part}.obj", "position": [0, 0, 0], "size": size,
             "color": list(COLS[part])}
        o.update(OPTICS.get(part, {}))
        objects.append(o)
    look = CAM + FWD * 10
    hfov = 2 * math.degrees(math.atan(T * 4 / 3))
    spec = {"sky": {"base_rgb": [0.55, 0.62, 0.66], "horizon_rgb": [0.8, 0.82, 0.8], "haze": 0.05, "cloud_cover": 20,
                    "sun": {"direction": [-0.6, 0.75, 0.2]}},
            "camera": {"position": [0, H * S, 0], "look_at": [float(look[0] * S), float(look[1] * S), float(look[2] * S)],
                       "fov_deg": round(hfov, 2)},
            "objects": objects}
    for line in scene_build(spec, name=name, render=True, render_timeout=600):
        if isinstance(line, str):
            print(line)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "mall_atrium")
