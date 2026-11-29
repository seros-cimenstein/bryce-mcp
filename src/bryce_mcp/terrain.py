"""Procedural heightmaps (float arrays in [0, 1]) plus erosion, colouring and shaded previews."""

from __future__ import annotations

import numpy as np

from .noise import fbm2, perlin2, ridged2

KINDS = ("rolling", "mountains", "canyon", "island", "dunes", "mesa")

# Natural peak height as a fraction of terrain width, used when the caller gives no explicit height.
RELIEF = {"rolling": 0.15, "mountains": 0.3, "canyon": 0.18, "island": 0.18, "dunes": 0.06, "mesa": 0.15}


def _grid(size: int, scale: float) -> tuple[np.ndarray, np.ndarray]:
    t = np.linspace(0.0, scale, size, endpoint=False)
    return np.meshgrid(t, t)


def _norm(h: np.ndarray) -> np.ndarray:
    lo, hi = float(h.min()), float(h.max())
    return (h - lo) / (hi - lo) if hi > lo else np.zeros_like(h)


def _warp(x: np.ndarray, y: np.ndarray, seed: int, strength: float) -> tuple[np.ndarray, np.ndarray]:
    wx = fbm2(x + 5.2, y + 1.3, seed + 101, octaves=4)
    wy = fbm2(x + 9.7, y + 2.8, seed + 202, octaves=4)
    return x + strength * wx, y + strength * wy


def _terrace(h: np.ndarray, steps: int, sharpness: float) -> np.ndarray:
    s = h * steps
    base = np.floor(s)
    frac = s - base
    # Steep risers, flat treads: power curve on each step's fractional part.
    frac = frac**sharpness
    return (base + frac) / steps


def thermal_erosion(h: np.ndarray, iterations: int = 40, talus: float | None = None, rate: float = 0.5) -> np.ndarray:
    """Moves material downhill wherever slope exceeds the talus angle; softens noise into scree slopes."""
    h = h.copy()
    n = h.shape[0]
    if talus is None:
        talus = 4.0 / n
    for _ in range(iterations):
        delta = np.zeros_like(h)
        # One signed difference per axis covers both neighbours; slicing keeps the map edges from wrapping.
        dx = h[:, :-1] - h[:, 1:]
        mx = np.sign(dx) * np.maximum(np.abs(dx) - talus, 0.0) * (rate * 0.25)
        delta[:, :-1] -= mx
        delta[:, 1:] += mx
        dy = h[:-1, :] - h[1:, :]
        my = np.sign(dy) * np.maximum(np.abs(dy) - talus, 0.0) * (rate * 0.25)
        delta[:-1, :] -= my
        delta[1:, :] += my
        h += delta
    return h


def generate(
    kind: str,
    size: int = 512,
    seed: int = 1,
    scale: float = 4.0,
    roughness: float = 0.5,
    erosion: int = 0,
) -> np.ndarray:
    """Return a size x size float64 heightmap in [0, 1].

    scale: number of large features across the map. roughness: 0 smooth .. 1 jagged (octave gain).
    erosion: thermal erosion iterations (0 = kind default).
    """
    if kind not in KINDS:
        raise ValueError(f"unknown terrain kind {kind!r}; choose one of {', '.join(KINDS)}")
    gain = 0.3 + 0.4 * float(np.clip(roughness, 0.0, 1.0))
    x, y = _grid(size, scale)
    default_erosion = 0

    if kind == "rolling":
        h = fbm2(x * 0.7, y * 0.7, seed, octaves=5, gain=gain * 0.75)
        h = _norm(h) ** 1.1
    elif kind == "mountains":
        # Low-frequency envelope gives distinct massifs and valleys; ridged noise carves crests into them.
        env = _norm(fbm2(x * 0.45, y * 0.45, seed + 21, octaves=3))
        wx, wy = _warp(x, y, seed, 0.35)
        r = ridged2(wx, wy, seed, octaves=8, gain=gain + 0.05)
        h = _norm(r * (0.25 + 0.75 * env**0.6)) ** 1.1
        default_erosion = 60
    elif kind == "canyon":
        # Flat plateau cut by a winding main gorge plus narrower tributaries, with stepped walls.
        wx, wy = _warp(x, y, seed, 0.6)
        plateau = 0.82 + 0.1 * fbm2(wx, wy, seed, octaves=5, gain=gain)
        main = np.abs(perlin2(wx * 0.45, wy * 0.45, seed + 55)) / 0.28
        trib = np.abs(perlin2(wx * 1.3, wy * 1.3, seed + 66)) / 0.12 + 0.5
        dist = np.clip(np.minimum(main, trib), 0.0, 1.0)
        walls = _terrace(dist, steps=4, sharpness=2.0)
        floor = 0.1 + 0.02 * fbm2(x * 4, y * 4, seed + 7, octaves=3)
        h = floor + (plateau - floor) * walls
        default_erosion = 24
    elif kind == "island":
        wx, wy = _warp(x, y, seed, 0.3)
        base = _norm(fbm2(wx, wy, seed, octaves=7, gain=gain))
        c = np.linspace(-1.0, 1.0, size, endpoint=False)
        cx, cy = np.meshgrid(c, c)
        r = np.sqrt(cx**2 + cy**2) + 0.25 * fbm2(x * 0.5, y * 0.5, seed + 9, octaves=3)
        falloff = np.clip(1.0 - r / 0.95, 0.0, 1.0) ** 1.2
        h = base * falloff
        sea = 0.08
        h = np.where(h > sea, h, sea * (h / sea) ** 3)
        h = _norm(h) ** 1.2
        default_erosion = 15
    elif kind == "dunes":
        wx, wy = _warp(x, y, seed, 0.6)
        angle = np.random.default_rng(seed).uniform(0, np.pi)
        d = (wx * np.cos(angle) + wy * np.sin(angle)) * 1.5
        phase = d - np.floor(d)
        # Asymmetric profile: long windward slope, short steep slip face.
        profile = np.where(phase < 0.78, phase / 0.78, (1.0 - phase) / 0.22)
        profile = profile**1.5
        amp = 0.5 + 0.5 * _norm(fbm2(x * 0.5, y * 0.5, seed + 3, octaves=3))
        h = profile * amp + 0.15 * fbm2(x * 2, y * 2, seed + 4, octaves=4, gain=gain)
        h = _norm(h)
    elif kind == "mesa":
        wx, wy = _warp(x, y, seed, 0.4)
        n = _norm(fbm2(wx, wy, seed, octaves=6, gain=gain))
        cap = 1.0 / (1.0 + np.exp(-(n - 0.55) * 10.0))
        detail = 0.08 * fbm2(x * 3, y * 3, seed + 8, octaves=5, gain=gain)
        h = _terrace(_norm(0.85 * cap + 0.25 * n + detail), steps=4, sharpness=2.2)
        h = _norm(h)
        default_erosion = 40

    # Defaults are tuned at 512 px; erosion moves material one pixel per pass, so scale with resolution.
    iters = erosion if erosion > 0 else round(default_erosion * size / 512)
    if iters:
        h = _norm(thermal_erosion(h, iters))
    return h


# --- colouring -----------------------------------------------------------------

# Each palette: (height, rgb) bands, a rock colour for steep slopes, optional snow (line, rgb) that holds on gentle slopes.
PALETTES: dict[str, dict] = {
    "alpine": {
        "bands": [(0.0, (62, 84, 46)), (0.3, (84, 102, 58)), (0.5, (110, 104, 88)), (0.7, (140, 136, 130))],
        "rock": (104, 98, 92),
        "snow": (0.68, (240, 242, 248)),
    },
    "desert": {
        "bands": [(0.0, (196, 156, 104)), (0.4, (204, 140, 86)), (0.7, (176, 108, 70)), (0.9, (150, 90, 62))],
        "rock": (150, 92, 64),
    },
    "temperate": {
        "bands": [(0.0, (196, 186, 140)), (0.06, (74, 112, 52)), (0.45, (58, 90, 44)), (0.75, (98, 96, 78)), (0.92, (140, 136, 128))],
        "rock": (96, 92, 84),
    },
    "volcanic": {
        "bands": [(0.0, (40, 36, 34)), (0.5, (58, 50, 46)), (0.8, (84, 64, 52)), (0.95, (120, 60, 40))],
        "rock": (30, 28, 28),
    },
    "tropical": {
        "bands": [(0.0, (232, 214, 170)), (0.1, (52, 128, 60)), (0.5, (40, 100, 48)), (0.8, (90, 104, 70))],
        "rock": (92, 88, 76),
    },
}


def slope(h: np.ndarray, height_scale: float) -> np.ndarray:
    gy, gx = np.gradient(h * height_scale * h.shape[0])
    return np.sqrt(gx**2 + gy**2)


def colorize(h: np.ndarray, palette: str = "alpine", seed: int = 1, height_scale: float = 0.25) -> np.ndarray:
    """RGB uint8 texture: height bands blended smoothly, steep slopes become rock, noise breaks up banding."""
    if palette not in PALETTES:
        raise ValueError(f"unknown palette {palette!r}; choose one of {', '.join(PALETTES)}")
    pal = PALETTES[palette]
    n = h.shape[0]
    x, y = _grid(n, 24.0)
    jitter = 0.04 * fbm2(x, y, seed + 77, octaves=5)
    hh = np.clip(h + jitter, 0.0, 1.0)

    bands = pal["bands"]
    stops = np.array([b[0] for b in bands])
    cols = np.array([b[1] for b in bands], dtype=np.float64)
    rgb = np.empty(h.shape + (3,))
    for c in range(3):
        rgb[..., c] = np.interp(hh, stops, cols[:, c])

    s = slope(h, height_scale)
    rock_w = np.clip((s - 0.75) / 0.6, 0.0, 1.0)[..., None]
    rgb = rgb * (1 - rock_w) + np.array(pal["rock"], dtype=np.float64) * rock_w
    if "snow" in pal:
        line, snow = pal["snow"]
        snow_w = (np.clip((hh - line) / 0.08, 0.0, 1.0) * np.clip((1.6 - s) / 0.6, 0.0, 1.0))[..., None]
        rgb = rgb * (1 - snow_w) + np.array(snow, dtype=np.float64) * snow_w

    grain = 1.0 + 0.10 * fbm2(x * 4, y * 4, seed + 91, octaves=4)
    rgb *= grain[..., None]
    return np.clip(rgb, 0, 255).astype(np.uint8)


def hillshade(h: np.ndarray, height_scale: float = 0.25, azimuth: float = 315.0, altitude: float = 40.0) -> np.ndarray:
    """Lambert shading in [0, 1] from a light at azimuth/altitude (degrees)."""
    gy, gx = np.gradient(h * height_scale * h.shape[0])
    az = np.radians(azimuth)
    alt = np.radians(altitude)
    nx, ny, nz = -gx, -gy, np.ones_like(h)
    norm = np.sqrt(nx**2 + ny**2 + nz**2)
    lx, ly, lz = np.cos(alt) * np.cos(az), np.cos(alt) * np.sin(az), np.sin(alt)
    return np.clip((nx * lx + ny * ly + nz * lz) / norm, 0.0, 1.0)


def shaded_preview(h: np.ndarray, rgb: np.ndarray, height_scale: float = 0.25) -> np.ndarray:
    """Top-down view: the colour texture `rgb` lit by hillshade."""
    shade = hillshade(h, height_scale)
    out = rgb.astype(np.float64) * (0.5 + 0.65 * shade[..., None])
    return np.clip(out, 0, 255).astype(np.uint8)
