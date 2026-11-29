"""Tileable procedural textures for Bryce's Materials Lab / picture editor."""

from __future__ import annotations

import numpy as np

from .noise import fbm2, perlin2

KINDS = ("rock", "marble", "wood", "clouds", "sand", "grass", "lava")


def _tile_grid(size: int, cells: int) -> tuple[np.ndarray, np.ndarray]:
    t = np.linspace(0.0, cells, size, endpoint=False)
    return np.meshgrid(t, t)


def _ramp(v: np.ndarray, stops: list[tuple[float, tuple[int, int, int]]]) -> np.ndarray:
    pos = np.array([s[0] for s in stops])
    cols = np.array([s[1] for s in stops], dtype=np.float64)
    out = np.empty(v.shape + (3,))
    for c in range(3):
        out[..., c] = np.interp(v, pos, cols[:, c])
    return out


def _n01(v: np.ndarray) -> np.ndarray:
    lo, hi = float(v.min()), float(v.max())
    return (v - lo) / (hi - lo) if hi > lo else np.zeros_like(v)


def generate(kind: str, size: int = 1024, seed: int = 1, scale: int = 4) -> np.ndarray:
    """RGB uint8, seamless when tiled. scale = feature cells across the texture (integer for tiling)."""
    if kind not in KINDS:
        raise ValueError(f"unknown texture kind {kind!r}; choose one of {', '.join(KINDS)}")
    scale = max(1, int(scale))
    x, y = _tile_grid(size, scale)
    f = lambda sx, sy, s, o=6, g=0.5: fbm2(sx, sy, s, octaves=o, gain=g, period=scale)  # noqa: E731

    if kind == "rock":
        base = _n01(f(x, y, seed, 7, 0.55))
        cracks = np.abs(perlin2(x * 2, y * 2, seed + 3, period=scale * 2))
        crack = np.clip(cracks / 0.06, 0, 1) ** 0.5
        rgb = _ramp(base, [(0, (70, 66, 62)), (0.5, (118, 112, 104)), (1, (170, 164, 152))])
        rgb *= (0.75 + 0.25 * crack)[..., None]
        speck = _n01(f(x * 8, y * 8, seed + 9, 2))
        rgb *= (0.92 + 0.16 * speck)[..., None]
    elif kind == "marble":
        turb = f(x, y, seed, 7, 0.6)
        # Diagonal bands (x + y keeps the period), heavily warped so veins wander.
        veins = np.sin(((x + y) / scale) * 2 * np.pi * 2 + 9.0 * turb)
        v = 1 - np.abs(veins) ** 0.2
        rgb = _ramp(v, [(0, (232, 230, 224)), (0.6, (205, 200, 194)), (0.85, (120, 118, 122)), (1, (60, 58, 66))])
    elif kind == "wood":
        # Concentric rings around a wrapped vertical axis; tiling holds because x and y use periodic noise.
        warp = f(x, y, seed, 4, 0.5)
        r = np.sin((x / scale) * 2 * np.pi * scale * 2 + 3.0 * warp + 0.4 * f(x * 4, y, seed + 2, 3))
        ring = (r * 0.5 + 0.5) ** 3
        grain = _n01(f(x * 12, y, seed + 5, 3))
        v = np.clip(0.75 * ring + 0.25 * grain, 0, 1)
        rgb = _ramp(v, [(0, (150, 100, 58)), (0.5, (124, 80, 44)), (1, (82, 50, 26))])
    elif kind == "clouds":
        v = _n01(f(x, y, seed, 7, 0.55))
        v = np.clip((v - 0.4) / 0.5, 0, 1) ** 1.2
        rgb = _ramp(v, [(0, (70, 120, 200)), (0.4, (150, 180, 225)), (1, (250, 250, 252))])
    elif kind == "sand":
        ripple = np.sin((y / scale) * 2 * np.pi * scale * 6 + 2.5 * f(x, y, seed, 4))
        grain = _n01(f(x * 16, y * 16, seed + 4, 2))
        v = np.clip(0.5 + 0.25 * ripple + 0.25 * (grain - 0.5), 0, 1)
        rgb = _ramp(v, [(0, (184, 150, 104)), (0.5, (214, 182, 132)), (1, (236, 210, 164))])
    elif kind == "grass":
        patches = _n01(f(x, y, seed, 5, 0.5))
        blades = _n01(f(x * 32, y * 32, seed + 6, 2))
        v = np.clip(0.6 * patches + 0.4 * blades, 0, 1)
        rgb = _ramp(v, [(0, (46, 70, 28)), (0.45, (72, 106, 40)), (0.8, (110, 132, 58)), (1, (146, 150, 82))])
    elif kind == "lava":
        flow = _n01(f(x, y, seed, 6, 0.55))
        crust = np.abs(perlin2(x * 2, y * 2, seed + 1, period=scale * 2))
        glow = np.clip(1 - crust / 0.12, 0, 1) * (0.5 + 0.5 * flow)
        rgb = _ramp(flow, [(0, (24, 20, 20)), (1, (60, 50, 46))])
        hot = _ramp(glow, [(0, (0, 0, 0)), (0.5, (200, 40, 10)), (0.8, (255, 140, 20)), (1, (255, 230, 120))])
        rgb = np.maximum(rgb, hot)
    return np.clip(rgb, 0, 255).astype(np.uint8)
