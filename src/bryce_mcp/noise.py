"""Vectorised gradient / value noise in numpy. Optional lattice period makes output tileable."""

from __future__ import annotations

import numpy as np

_ANGLES = np.linspace(0.0, 2.0 * np.pi, 16, endpoint=False)
_GRADS = np.stack([np.cos(_ANGLES), np.sin(_ANGLES)], axis=-1)


def _perm(seed: int) -> np.ndarray:
    p = np.random.default_rng(seed).permutation(256)
    return np.concatenate([p, p]).astype(np.int64)


def _fade(t: np.ndarray) -> np.ndarray:
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def perlin2(x: np.ndarray, y: np.ndarray, seed: int = 0, period: int | None = None) -> np.ndarray:
    """2D gradient noise, roughly in [-1, 1]. `period` (lattice cells) wraps the lattice for tiling."""
    perm = _perm(seed)
    x0f = np.floor(x)
    y0f = np.floor(y)
    fx = x - x0f
    fy = y - y0f
    x0 = x0f.astype(np.int64)
    y0 = y0f.astype(np.int64)
    x1 = x0 + 1
    y1 = y0 + 1
    if period:
        x0, x1, y0, y1 = x0 % period, x1 % period, y0 % period, y1 % period

    def grad(ix: np.ndarray, iy: np.ndarray, dx: np.ndarray, dy: np.ndarray) -> np.ndarray:
        h = perm[(perm[ix & 255] + iy) & 255] & 15
        g = _GRADS[h]
        return g[..., 0] * dx + g[..., 1] * dy

    n00 = grad(x0, y0, fx, fy)
    n10 = grad(x1, y0, fx - 1.0, fy)
    n01 = grad(x0, y1, fx, fy - 1.0)
    n11 = grad(x1, y1, fx - 1.0, fy - 1.0)
    u = _fade(fx)
    v = _fade(fy)
    nx0 = n00 + u * (n10 - n00)
    nx1 = n01 + u * (n11 - n01)
    return (nx0 + v * (nx1 - nx0)) * 1.41421356


def fbm2(
    x: np.ndarray,
    y: np.ndarray,
    seed: int = 0,
    octaves: int = 6,
    lacunarity: float = 2.0,
    gain: float = 0.5,
    period: int | None = None,
) -> np.ndarray:
    """Fractal sum of perlin2, normalised to roughly [-1, 1]."""
    total = np.zeros_like(x, dtype=np.float64)
    amp = 1.0
    freq = 1.0
    norm = 0.0
    for o in range(octaves):
        p = int(round(period * freq)) if period else None
        total += amp * perlin2(x * freq, y * freq, seed + o * 1013, p)
        norm += amp
        amp *= gain
        freq *= lacunarity
    return total / norm


def ridged2(
    x: np.ndarray,
    y: np.ndarray,
    seed: int = 0,
    octaves: int = 8,
    lacunarity: float = 2.0,
    gain: float = 0.5,
    sharpness: float = 2.0,
) -> np.ndarray:
    """Ridged multifractal in [0, 1]: sharp crests, detail concentrated on ridges."""
    total = np.zeros_like(x, dtype=np.float64)
    weight = np.ones_like(x, dtype=np.float64)
    amp = 1.0
    freq = 1.0
    norm = 0.0
    for o in range(octaves):
        n = 1.0 - np.abs(perlin2(x * freq, y * freq, seed + o * 7919))
        n = n**sharpness
        n *= weight
        weight = np.clip(n * 1.6, 0.0, 1.0)
        total += n * amp
        norm += amp
        amp *= gain
        freq *= lacunarity
    return total / norm


def value3(p: np.ndarray, seed: int = 0) -> np.ndarray:
    """3D value noise in [-1, 1] for points p of shape (..., 3)."""
    rng = np.random.default_rng(seed)
    table = rng.uniform(-1.0, 1.0, 4096)
    pf = np.floor(p)
    f = p - pf
    i = pf.astype(np.int64)
    u = _fade(f)

    def h(dx: int, dy: int, dz: int) -> np.ndarray:
        ix = i[..., 0] + dx
        iy = i[..., 1] + dy
        iz = i[..., 2] + dz
        k = (ix * 73856093) ^ (iy * 19349663) ^ (iz * 83492791)
        return table[k % 4096]

    c000, c100 = h(0, 0, 0), h(1, 0, 0)
    c010, c110 = h(0, 1, 0), h(1, 1, 0)
    c001, c101 = h(0, 0, 1), h(1, 0, 1)
    c011, c111 = h(0, 1, 1), h(1, 1, 1)
    ux, uy, uz = u[..., 0], u[..., 1], u[..., 2]
    x00 = c000 + ux * (c100 - c000)
    x10 = c010 + ux * (c110 - c010)
    x01 = c001 + ux * (c101 - c001)
    x11 = c011 + ux * (c111 - c011)
    y0 = x00 + uy * (x10 - x00)
    y1 = x01 + uy * (x11 - x01)
    return y0 + uz * (y1 - y0)


def fbm3(p: np.ndarray, seed: int = 0, octaves: int = 5, gain: float = 0.5) -> np.ndarray:
    total = np.zeros(p.shape[:-1])
    amp = 1.0
    freq = 1.0
    norm = 0.0
    for o in range(octaves):
        total += amp * value3(p * freq, seed + o * 31)
        norm += amp
        amp *= gain
        freq *= 2.0
    return total / norm
