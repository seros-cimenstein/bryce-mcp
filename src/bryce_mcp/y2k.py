"""Y2K scene generator: seeded scene_build specs in the late-90s Bryce look.

Each theme composes a hero object, supporting shapes, a floor and a gradient sky. The seed varies
palette, layout and counts; the same theme and seed always give the same spec.

Material notes for Bryce 3.0's plain material: chrome is a dark diffuse colour with full reflection.
Transparency adds the diffuse colour on top of what shows through, so glass needs a dark colour too;
a bright colour turns a transparent object milky white.
"""

from __future__ import annotations

import math
import random

THEMES = ("chrome", "sunset", "bubble", "cyber")

_CHROME = {"color": [0.1, 0.1, 0.12], "reflection": 1.0, "specular": 1.0}
_SOFT_CHROME = {"color": [0.3, 0.3, 0.36], "reflection": 0.75, "specular": 1.0}


def _glass(tint: tuple[float, float, float]) -> dict:
    return {"color": [round(c * 0.08, 3) for c in tint], "transparency": 0.9, "reflection": 0.1, "specular": 1.0}


def _gloss(rgb: tuple[float, float, float]) -> dict:
    return {"color": list(rgb), "reflection": 0.25, "specular": 1.0}


def _jitter(rng: random.Random, rgb: tuple[float, float, float], amount: float = 0.06) -> list[float]:
    return [round(min(1.0, max(0.0, c + rng.uniform(-amount, amount))), 3) for c in rgb]


def _checker(rng: random.Random, light: list[float], dark: list[float], tile: float, n: int) -> list[dict]:
    """A dark ground plane plus raised light tiles on alternating squares: n x n tiles centred on the origin."""
    out = [{"type": "ground", "name": "Floor", "position": [0, -1.2, 0], "color": dark}]
    half = n * tile / 2
    for i in range(n):
        for j in range(n):
            if (i + j) % 2 == 0:
                out.append({"type": "cube", "name": f"Tile {i}-{j}",
                            "position": [round(-half + (i + 0.5) * tile, 2), -0.5, round(-half + (j + 0.5) * tile, 2)],
                            "size": [tile, 1, tile], "color": light})
    return out


def _grid(color: list[float], spacing: float, half_width: float, z_start: float, z_end: float) -> list[dict]:
    """Neon floor grid: thin bars along Z every `spacing` across ±half_width, and bars along X from z_start to z_end."""
    out = []
    length = z_end - z_start
    for k in range(int(2 * half_width / spacing) + 1):
        x = round(-half_width + k * spacing, 2)
        out.append({"type": "cube", "name": f"Grid x{k}", "position": [x, 0.1, (z_start + z_end) / 2],
                    "size": [0.6, 0.2, length], "color": color})
    for k in range(int(length / spacing) + 1):
        out.append({"type": "cube", "name": f"Grid z{k}", "position": [0, 0.1, round(z_start + k * spacing, 2)],
                    "size": [2 * half_width, 0.2, 0.6], "color": color})
    return out


def _orbit(rng: random.Random, count: int, radius: tuple[float, float], height: tuple[float, float],
           size: tuple[float, float], front: bool = True) -> list[tuple[list[float], float]]:
    """Positions around the hero, kept out of its silhouette and spread across the frame."""
    out = []
    for k in range(count):
        side = -1 if k % 2 == 0 else 1
        angle = math.radians(rng.uniform(15, 75) if front else rng.uniform(15, 165))
        r = rng.uniform(*radius)
        s = rng.uniform(*size)
        x = side * r * math.cos(angle)
        z = -r * math.sin(angle) * (0.6 if front else 1.0) + rng.uniform(-10, 25)
        out.append(([round(x, 2), round(rng.uniform(*height) + s / 2, 2), round(z, 2)], round(s, 2)))
    return out


def _chrome(rng: random.Random) -> dict:
    sky = rng.choice([((0.08, 0.1, 0.4), (1.0, 0.6, 0.85)), ((0.02, 0.05, 0.2), (0.4, 0.85, 1.0)),
                      ((0.25, 0.1, 0.45), (1.0, 0.85, 0.55))])
    floor = rng.choice([([0.95, 0.95, 1.0], [0.05, 0.02, 0.15]), ([1.0, 0.85, 0.95], [0.1, 0.0, 0.2]),
                        ([0.85, 1.0, 1.0], [0.0, 0.08, 0.18])])
    accents = [(1.0, 0.1, 0.7), (0.1, 0.9, 1.0), (0.6, 0.2, 1.0), (1.0, 0.75, 0.1)]
    objs = _checker(rng, *floor, tile=20, n=10)
    hero = rng.choice(["sphere", "torus"])
    if hero == "sphere":
        objs.append({"type": "sphere", "name": "Hero", "position": [0, 16, 10], "size": [32, 32, 32], **_CHROME})
    else:
        # Bryce's torus stands upright facing the camera; its depth is the tube diameter (a quarter of the width).
        objs.append({"type": "torus", "name": "Hero", "position": [0, 20, 10], "size": [40, 40, 10],
                     "rotation_deg": [0, rng.uniform(-35, 35), 0], **_CHROME})
    for k, (pos, s) in enumerate(_orbit(rng, rng.randint(3, 5), (38, 70), (0, 0), (10, 18))):
        kind = rng.choice(["sphere", "sphere", "cube", "pyramid", "cone"])
        mat = rng.choice([_CHROME, _SOFT_CHROME, _gloss(rng.choice(accents))])
        obj = {"type": kind, "name": f"Satellite {k + 1}", "position": pos, "size": [s, s, s], **mat}
        if kind == "cube":
            obj["rotation_deg"] = [0, rng.uniform(15, 75), 0]
        objs.append(obj)
    return {"sky": {"base_rgb": list(sky[0]), "horizon_rgb": list(sky[1]), "haze": 0.15, "cloud_cover": 0,
                    "sun": {"azimuth_deg": rng.uniform(145, 195), "elevation_deg": rng.uniform(30, 45)}},
            "camera": {"position": [rng.uniform(-25, 25), 42, -125], "look_at": [0, 10, 5], "fov_deg": 60},
            "objects": objs}


def _sunset(rng: random.Random) -> dict:
    sky = rng.choice([((0.18, 0.05, 0.4), (1.0, 0.45, 0.35)), ((0.3, 0.05, 0.35), (1.0, 0.6, 0.2)),
                      ((0.1, 0.05, 0.3), (1.0, 0.35, 0.6))])
    neon = rng.choice([(1.0, 0.15, 0.75), (0.1, 0.95, 0.95), (1.0, 0.5, 0.1)])
    objs = [{"type": "water", "name": "Sea", "position": [0, 0, 0], "color": [0.12, 0.03, 0.25],
             "reflection": 0.7, "transparency": 0}]
    objs.append({"type": "torus", "name": "Hero ring", "position": [0, 34, 40], "size": [64, 64, 16], **_CHROME})
    objs.append({"type": "sphere", "name": "Hero orb", "position": [0, 34, 40], "size": [24, 24, 24],
                 **_gloss(neon)})
    for k in range(rng.randint(4, 6)):
        side = -1 if k % 2 == 0 else 1
        x = side * rng.uniform(70, 150)
        z = rng.uniform(80, 220)
        w = rng.uniform(40, 70)
        h = w * rng.uniform(0.55, 0.8)
        objs.append({"type": "pyramid", "name": f"Pyramid {k + 1}", "position": [round(x, 2), round(h / 2, 2), round(z, 2)],
                     "size": [round(w, 2), round(h, 2), round(w, 2)], "rotation_deg": [0, rng.uniform(0, 45), 0],
                     **_gloss(_jitter(rng, neon if k % 2 else (0.1, 0.9, 1.0)))})
    for k, (pos, s) in enumerate(_orbit(rng, rng.randint(2, 3), (40, 60), (8, 22), (6, 10))):
        objs.append({"type": "sphere", "name": f"Float {k + 1}", "position": pos, "size": [s, s, s], **_CHROME})
    return {"sky": {"base_rgb": list(sky[0]), "horizon_rgb": list(sky[1]), "haze": 0.3, "cloud_cover": rng.uniform(0, 12),
                    "fog": {"amount": 0.06, "thickness": 0.12, "rgb": [round(c * 0.8, 3) for c in sky[1]]},
                    "sun": {"azimuth_deg": rng.uniform(165, 195), "elevation_deg": rng.uniform(12, 22)}},
            "camera": {"position": [0, 12, -110], "look_at": [0, 30, 40], "fov_deg": 62},
            "objects": objs}


def _bubble(rng: random.Random) -> dict:
    tints = [(0.4, 0.85, 1.0), (0.5, 1.0, 0.7), (0.7, 0.8, 1.0), (1.0, 1.0, 1.0)]
    objs = [{"type": "water", "name": "Lagoon", "position": [0, 2, 0], "color": [0.05, 0.3, 0.45],
             "reflection": 0.55, "transparency": 0}]
    # Rounded "Bliss" hills: flattened glossy spheres, half sunk in the lagoon, overlapping across the horizon.
    x = -260.0
    k = 0
    while x < 260:
        k += 1
        w = rng.uniform(150, 240)
        h = w * rng.uniform(0.22, 0.35)
        objs.append({"type": "sphere", "name": f"Hill {k}", "position": [round(x + w / 2, 2), 2, round(rng.uniform(170, 230), 2)],
                     "size": [round(w, 2), round(h, 2), round(w * 0.6, 2)],
                     "color": _jitter(rng, (0.42, 0.92, 0.28)), "reflection": 0.05, "specular": 0.6})
        x += w * rng.uniform(0.55, 0.8)
    objs.append({"type": "sphere", "name": "Hero bubble", "position": [0, 28, 20], "size": [36, 36, 36],
                 **_glass(rng.choice(tints))})
    for k in range(rng.randint(6, 9)):
        side = -1 if k % 2 == 0 else 1
        s = round(rng.uniform(5, 13), 2)
        pos = [round(side * rng.uniform(24, 85), 2), round(rng.uniform(6, 55), 2), round(rng.uniform(-10, 70), 2)]
        objs.append({"type": "sphere", "name": f"Bubble {k + 1}", "position": pos, "size": [s, s, s],
                     **_glass(rng.choice(tints))})
    objs.append({"type": "sphere", "name": "Chrome drop", "position": [rng.choice([-1, 1]) * 30, 9, -10],
                 "size": [10, 10, 10], **_CHROME})
    return {"sky": {"base_rgb": [0.1, 0.35, 0.85], "horizon_rgb": [0.75, 0.95, 1.0], "haze": 0.03,
                    "cloud_cover": rng.uniform(25, 45),
                    "sun": {"azimuth_deg": rng.uniform(160, 195), "elevation_deg": rng.uniform(35, 45)}},
            "camera": {"position": [rng.uniform(-15, 15), 26, -110], "look_at": [0, 24, 20], "fov_deg": 60},
            "objects": objs}


def _cyber(rng: random.Random) -> dict:
    neon = rng.choice([[0.1, 1.0, 0.9], [1.0, 0.15, 0.8], [0.4, 0.3, 1.0]])
    objs = [{"type": "ground", "name": "Void", "position": [0, -0.5, 0], "color": [0.0, 0.0, 0.03]}]
    objs += _grid(neon, 20, 240, -100, 380)
    hero = rng.choice(["cube", "pyramid", "sphere"])
    pos = [0, 44, 30]
    obj = {"type": hero, "name": "Hero", "position": pos, "size": [22, 22, 22], **_CHROME}
    if hero != "sphere":
        obj["rotation_deg"] = [rng.uniform(25, 40), rng.uniform(30, 60), rng.uniform(-15, 15)]
    objs.append(obj)
    objs.append({"type": "torus", "name": "Halo", "position": pos, "size": [80, 80, 20],
                 "rotation_deg": [rng.uniform(-20, 20), rng.uniform(-30, 30), rng.uniform(-15, 15)], **_SOFT_CHROME})
    for k, (p, s) in enumerate(_orbit(rng, rng.randint(3, 4), (60, 95), (10, 50), (6, 12))):
        kind = rng.choice(["cube", "sphere", "cone"])
        o = {"type": kind, "name": f"Shard {k + 1}", "position": p, "size": [s, s, s],
             **(_CHROME if k % 2 else _gloss(neon))}
        if kind != "sphere":
            o["rotation_deg"] = [rng.uniform(0, 60), rng.uniform(0, 90), rng.uniform(0, 60)]
        objs.append(o)
    return {"sky": {"base_rgb": [0.0, 0.0, 0.05], "horizon_rgb": [round(c * 0.6, 3) for c in neon], "haze": 0.4,
                    "cloud_cover": 0, "fog": {"amount": 0.05, "thickness": 0.1, "rgb": [round(c * 0.4, 3) for c in neon]},
                    "sun": {"azimuth_deg": rng.uniform(150, 195), "elevation_deg": rng.uniform(35, 55)}},
            "camera": {"position": [rng.uniform(-20, 20), 34, -120], "look_at": [0, 34, 30], "fov_deg": 62},
            "objects": objs}


def spec(theme: str, seed: int) -> dict:
    """A scene_build spec for `theme` (one of THEMES); `seed` picks palette, layout and counts."""
    rng = random.Random(f"{theme}:{seed}")
    if theme == "chrome":
        return _chrome(rng)
    if theme == "sunset":
        return _sunset(rng)
    if theme == "bubble":
        return _bubble(rng)
    if theme == "cyber":
        return _cyber(rng)
    raise ValueError(f"unknown theme {theme!r}; choose from {', '.join(THEMES)}")
