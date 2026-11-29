"""Read Wavefront geometry and replace a version-2 Bryce triangle mesh payload."""

from math import hypot, isfinite
from pathlib import Path
from struct import Struct, pack_into

from .geometry import triangle_mesh

_VERTEX = Struct("<3d")
_UV = Struct("<2f")
_FACE = Struct("<9I3d4I")
_MISSING = 0xffffffff
_Vec3 = tuple[float, float, float]
_Vec2 = tuple[float, float]
_Corner = tuple[int, int | None, int | None]


def _unit(v: _Vec3) -> _Vec3:
    length = hypot(*v)
    if not length or not isfinite(length):
        raise ValueError("zero or non-finite normal (degenerate face?)")
    return v[0] / length, v[1] / length, v[2] / length


def _face_normal(a: _Vec3, b: _Vec3, c: _Vec3) -> _Vec3:
    x, y, z = (n - m for m, n in zip(a, b))
    u, v, w = (n - m for m, n in zip(a, c))
    return _unit((y * w - z * v, z * u - x * w, x * v - y * u))


def _index(word: str, count: int) -> int | None:
    if not word:
        return None
    value = int(word)
    if not value:
        raise ValueError("OBJ indices start at 1 (or -1 for the last element)")
    index = value - 1 if value > 0 else count + value
    if index < 0:
        raise ValueError(f"relative OBJ index {value} precedes its array")
    return index


def _corner(word: str, counts: tuple[int, int, int]) -> _Corner:
    fields = word.split("/")
    if len(fields) > 3 or not fields[0]:
        raise ValueError(f"invalid face corner {word!r}")
    p, t, n = (_index(field, count) for field, count in zip(fields + [""] * (3 - len(fields)), counts))
    return p, t, n


def _values(words: list[str], count: int) -> tuple[float, ...]:
    if len(words) < count:
        raise ValueError(f"expected at least {count} components")
    values = tuple(map(float, words[:count]))
    if not all(map(isfinite, values)):
        raise ValueError("geometry components must be finite")
    return values


def _read_obj(path: Path) -> tuple[list[_Vec3], list[_Vec3], list[_Vec2], list[tuple[int, tuple[_Corner, ...]]]]:
    vertices, normals, uvs, faces = [], [], [], []
    with path.open(encoding="utf-8-sig") as file:
        for line, source in enumerate(file, 1):
            fields = source.partition("#")[0].split()
            if not fields:
                continue
            kind, *values = fields
            try:
                if kind == "v":
                    vertices.append(_values(values, 3))
                elif kind == "vn":
                    normals.append(_unit(_values(values, 3)))
                elif kind == "vt":
                    u, v = _values(values + ["0"] if len(values) == 1 else values, 2)
                    if max(abs(u), abs(v)) > 3.4028234663852886e38:
                        raise ValueError("UV coordinate is outside the float32 range")
                    uvs.append((u, v))
                elif kind == "f":
                    if len(values) < 3:
                        raise ValueError("a polygon needs at least three corners")
                    counts = (len(vertices), len(uvs), len(normals))
                    polygon = tuple(_corner(word, counts) for word in values)
                    faces.extend((line, (polygon[0], a, b)) for a, b in zip(polygon[1:], polygon[2:]))
            except ValueError as exc:
                raise ValueError(f"{path}:{line}: {exc}") from exc
    if not vertices or not faces:
        raise ValueError(f"{path}: OBJ needs vertices and at least one face")
    return vertices, normals, uvs, faces


def replace_obj_geometry(payload: bytes, path: str | Path) -> bytearray:
    """Keep the rock's object header; replace its vertices, normals, UVs, and faces."""
    mesh = triangle_mesh(payload)
    if mesh.endian != "<":
        raise ValueError("OBJ embedding requires a little-endian Bryce mesh prototype")
    path = Path(path)
    vertices, normals, uvs, faces = _read_obj(path)
    # Validate against authored counts, before adding fallback face normals or UVs.
    authored = (len(vertices), len(uvs), len(normals))
    written_faces = bytearray(len(faces) * _FACE.size)
    default_uv = None
    used_uvs = False
    for i, (line, corners) in enumerate(faces):
        if any(index is not None and index >= count for corner in corners
               for index, count in zip(corner, authored)):
            raise ValueError(f"{path}:{line}: face index is outside its vertex, UV or normal array")
        vertex_indices, uv_indices, normal_indices = zip(*corners)
        try:
            face_normal = _face_normal(*(vertices[index] for index in vertex_indices))
        except ValueError as exc:
            raise ValueError(f"{path}:{line}: {exc}") from exc
        if None in normal_indices:
            generated = len(normals)
            normals.append(face_normal)
            normal_indices = tuple(generated if index is None else index for index in normal_indices)
        has_uv = any(index is not None for index in uv_indices)
        if has_uv:
            used_uvs = True
            if None in uv_indices and default_uv is None:
                default_uv = len(uvs)
                uvs.append((0.0, 0.0))
            color_or_uv = tuple(default_uv if index is None else index for index in uv_indices)
        else:
            color_or_uv = (_MISSING,) * 3
        # Last-word bit 0 indicates normals; bit 1 indicates corner UV indices.
        flags = 3 if has_uv else 1
        _FACE.pack_into(written_faces, i * _FACE.size, *vertex_indices, *normal_indices,
                        *color_or_uv, *face_normal, 0, 0, 0, flags)
    if not used_uvs:
        uvs.clear()

    low, high = tuple(map(min, zip(*vertices))), tuple(map(max, zip(*vertices)))
    header_end = mesh.vertex_offset
    data = bytearray(header_end + (len(vertices) + len(normals)) * _VERTEX.size + len(uvs) * _UV.size)
    data[:header_end] = payload[:header_end]
    pack_into("<4I", data, 0x284, len(vertices), len(normals), len(faces), len(uvs))
    pack_into("<6d", data, 0x294, *low, *high)
    offset = header_end
    for points, struct in ((vertices, _VERTEX), (normals, _VERTEX), (uvs, _UV)):
        for point in points:
            struct.pack_into(data, offset, *point)
            offset += struct.size
    data.extend(written_faces)
    return data
