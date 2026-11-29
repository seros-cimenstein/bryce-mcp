"""OBJ/MTL writing: heightmap meshes, procedural rocks, arbitrary geometry, and a small software preview renderer."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .noise import fbm3


def vertex_normals(verts: np.ndarray, faces: np.ndarray) -> np.ndarray:
    v0, v1, v2 = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    vn = np.zeros_like(verts)
    for k in range(3):
        np.add.at(vn, faces[:, k], fn)
    length = np.linalg.norm(vn, axis=1, keepdims=True)
    return vn / np.where(length > 0, length, 1.0)


def write_obj(
    path: Path,
    verts: np.ndarray,
    faces: np.ndarray,
    uvs: np.ndarray | None = None,
    normals: bool = True,
    material: str | None = None,
    texture: Path | None = None,
    color: tuple[float, float, float] = (0.7, 0.7, 0.7),
) -> list[Path]:
    """Write a triangle mesh (0-based faces) as OBJ + MTL. Returns written paths."""
    path = Path(path)
    name = material or path.stem
    mtl = path.with_suffix(".mtl")
    lines = [f"Kd {color[0]:.4f} {color[1]:.4f} {color[2]:.4f}", "Ka 0 0 0", "Ks 0.05 0.05 0.05", "Ns 10", "illum 2"]
    if texture is not None:
        lines.append(f"map_Kd {Path(texture).name}")
    mtl.write_text(f"newmtl {name}\n" + "\n".join(lines) + "\n")

    vn = vertex_normals(verts, faces) if normals else None
    f1 = faces + 1
    with path.open("w") as fh:
        fh.write(f"# bryce-mcp\nmtllib {mtl.name}\no {name}\n")
        np.savetxt(fh, verts, fmt="v %.5f %.5f %.5f")
        if uvs is not None:
            np.savetxt(fh, uvs, fmt="vt %.5f %.5f")
        if vn is not None:
            np.savetxt(fh, vn, fmt="vn %.4f %.4f %.4f")
        fh.write(f"usemtl {name}\ns 1\n")
        if uvs is not None and vn is not None:
            idx = np.repeat(f1, 3, axis=1)
            np.savetxt(fh, idx, fmt="f %d/%d/%d %d/%d/%d %d/%d/%d")
        elif uvs is not None:
            np.savetxt(fh, np.repeat(f1, 2, axis=1), fmt="f %d/%d %d/%d %d/%d")
        elif vn is not None:
            np.savetxt(fh, np.repeat(f1, 2, axis=1), fmt="f %d//%d %d//%d %d//%d")
        else:
            np.savetxt(fh, f1, fmt="f %d %d %d")
    return [path, mtl]


def block_mean(a: np.ndarray, step: int) -> np.ndarray:
    """Downsample the first two axes by averaging step x step blocks (no aliasing, unlike striding)."""
    if step <= 1:
        return a
    r, c = (a.shape[0] // step) * step, (a.shape[1] // step) * step
    a = a[:r, :c]
    return a.reshape(r // step, step, c // step, step, *a.shape[2:]).mean(axis=(1, 3))


def heightmap_mesh(h: np.ndarray, width: float = 100.0, height: float = 25.0, step: int = 1) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Grid mesh, Y up, centred on origin. step>1 decimates by block averaging. Returns verts, faces, uvs."""
    hs = block_mean(h, step)
    rows, cols = hs.shape
    xs = np.linspace(-width / 2, width / 2, cols)
    zs = np.linspace(-width / 2, width / 2, rows)
    gx, gz = np.meshgrid(xs, zs)
    verts = np.stack([gx, hs * height, gz], axis=-1).reshape(-1, 3)
    u, v = np.meshgrid(np.linspace(0, 1, cols), np.linspace(1, 0, rows))
    uvs = np.stack([u, v], axis=-1).reshape(-1, 2)
    i = np.arange(rows * cols).reshape(rows, cols)
    a, b = i[:-1, :-1].ravel(), i[:-1, 1:].ravel()
    c, d = i[1:, :-1].ravel(), i[1:, 1:].ravel()
    # Winding chosen so normals point +Y.
    faces = np.concatenate([np.stack([a, c, b], 1), np.stack([b, c, d], 1)])
    return verts, faces, uvs


def icosphere(subdiv: int = 4) -> tuple[np.ndarray, np.ndarray]:
    t = (1 + 5**0.5) / 2
    v = [(-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0), (0, -1, t), (0, 1, t), (0, -1, -t), (0, 1, -t), (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1)]
    f = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
         (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)]
    verts = [np.array(p, dtype=np.float64) / np.linalg.norm(p) for p in v]
    faces = f
    for _ in range(subdiv):
        cache: dict[tuple[int, int], int] = {}

        def mid(a: int, b: int) -> int:
            key = (a, b) if a < b else (b, a)
            if key not in cache:
                m = verts[a] + verts[b]
                verts.append(m / np.linalg.norm(m))
                cache[key] = len(verts) - 1
            return cache[key]

        nf = []
        for a, b, c in faces:
            ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
            nf += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        faces = nf
    return np.array(verts), np.array(faces, dtype=np.int64)


def rock(seed: int = 1, size: float = 1.0, facets: int = 14, roughness: float = 0.5, flatten: float = 0.6, detail: int = 5) -> tuple[np.ndarray, np.ndarray]:
    """Faceted boulder: convex hull of random cutting planes (rounded), plus fbm surface noise."""
    rng = np.random.default_rng(seed)
    dirs, faces = icosphere(detail)
    normals = rng.normal(size=(facets, 3))
    normals /= np.linalg.norm(normals, axis=1, keepdims=True)
    offsets = rng.uniform(0.7, 1.0, facets)
    # Distance along each direction to each plane; the smallest positive one is the hull surface.
    cos = dirs @ normals.T
    dist = np.where(cos > 1e-3, offsets[None, :] / np.maximum(cos, 1e-3), np.inf)
    r_hull = np.minimum(dist.min(axis=1), 1.25)
    # Soft-min against a sphere rounds the corners.
    r = -np.log(np.exp(-r_hull * 8) + np.exp(-1.15 * 8)) / 8
    r *= 1.0 + 0.18 * roughness * fbm3(dirs * 2.5, seed + 5, octaves=5)
    verts = dirs * r[:, None]
    verts[:, 1] *= flatten
    verts[:, 1] -= verts[:, 1].min()  # sit on the ground plane
    verts *= size / max(np.ptp(verts[:, 0]), np.ptp(verts[:, 2]))
    return verts, faces


def preview(verts: np.ndarray, faces: np.ndarray, size: int = 512, yaw: float = 35.0, pitch: float = 25.0,
            colors: np.ndarray | None = None) -> np.ndarray:
    """Flat-shaded orthographic z-buffer render, RGB uint8. `colors` = optional per-face rgb in [0,1]."""
    yw, pt = np.radians(yaw), np.radians(pitch)
    ry = np.array([[np.cos(yw), 0, np.sin(yw)], [0, 1, 0], [-np.sin(yw), 0, np.cos(yw)]])
    rx = np.array([[1, 0, 0], [0, np.cos(pt), -np.sin(pt)], [0, np.sin(pt), np.cos(pt)]])
    v = (verts - verts.mean(axis=0)) @ ry.T @ rx.T
    extent = np.abs(v[:, :2]).max() * 1.08
    px = (v[:, 0] / extent * 0.5 + 0.5) * (size - 1)
    py = (0.5 - v[:, 1] / extent * 0.5) * (size - 1)
    pz = v[:, 2]

    tri = faces
    a, b, c = v[tri[:, 0]], v[tri[:, 1]], v[tri[:, 2]]
    fn = np.cross(b - a, c - a)
    fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-12)
    light = np.array([-0.4, 0.7, -0.6])
    light /= np.linalg.norm(light)
    lum = 0.25 + 0.75 * np.clip(np.abs(fn @ light), 0, 1)
    base = colors if colors is not None else np.tile([0.72, 0.68, 0.62], (len(tri), 1))

    img = np.zeros((size, size, 3))
    zbuf = np.full((size, size), np.inf)
    for k in range(len(tri)):
        i0, i1, i2 = tri[k]
        xs = np.array([px[i0], px[i1], px[i2]])
        ys = np.array([py[i0], py[i1], py[i2]])
        x0, x1 = int(max(np.floor(xs.min()), 0)), int(min(np.ceil(xs.max()), size - 1))
        y0, y1 = int(max(np.floor(ys.min()), 0)), int(min(np.ceil(ys.max()), size - 1))
        if x1 < x0 or y1 < y0:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
        if abs(den) < 1e-9:
            continue
        w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den
        w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
        w2 = 1 - w0 - w1
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        if not inside.any():
            continue
        z = w0 * pz[i0] + w1 * pz[i1] + w2 * pz[i2]
        sub = zbuf[y0:y1 + 1, x0:x1 + 1]
        hit = inside & (z < sub)
        sub[hit] = z[hit]
        img[y0:y1 + 1, x0:x1 + 1][hit] = base[k] * lum[k]
    bg = np.all(img == 0, axis=-1)
    img[bg] = (0.13, 0.13, 0.15)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)
