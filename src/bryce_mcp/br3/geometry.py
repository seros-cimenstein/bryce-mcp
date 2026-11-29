"""Terrain height grids and triangle meshes embedded in Bryce resources."""

from array import array
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import repeat
from struct import Struct, iter_unpack, unpack_from
from sys import byteorder

from .container import FormatError


def payload_endian(payload: bytes) -> str | None:
    """Identify the native numeric order of ordinary Bryce resource payloads."""
    marker = payload[:8]
    if marker == b"\x01\x00\x00\x00" * 2:
        return "<"
    if marker in (b"\x00\x00\x00\x01\x00\x00\x00\x00", b"\x00\x00\x00\x00\x00\x00\x00\x01"):
        return ">"
    return None


def _require_endian(payload: bytes) -> str:
    endian = payload_endian(payload)
    if endian is None:
        raise FormatError("unknown Bryce resource byte order")
    return endian


@dataclass(frozen=True, slots=True)
class HeightGrid:
    side: int
    encoding: str
    offset: int  # Relative to the start of the payload.
    values: array


def _samples(raw: memoryview, endian: str) -> array:
    samples = array("H")
    samples.frombytes(raw)
    if (byteorder == "little") != (endian == "<"):
        samples.byteswap()
    return samples


def height_grid(payload: bytes) -> HeightGrid:
    """Read the inline square u16 grid of a C3dHeightField."""
    endian = _require_endian(payload)
    start = 0x384
    if len(payload) < start:
        raise FormatError("truncated C3dHeightField")
    side, _, tag, encoded_bytes = unpack_from(endian + "4I", payload, 0x2e0)
    count = side * side
    raw = memoryview(payload)[start:]
    if side and tag == 0 and not encoded_bytes and len(raw) == 2 * count:
        return HeightGrid(side, "raw u16", start, _samples(raw, endian))
    if not side or tag != 0x726c655f or len(raw) != encoded_bytes or len(raw) % 4:
        raise FormatError("unsupported C3dHeightField grid layout")
    # The run stream is always big endian, independent of the rest of the payload.
    values = array("H")
    for run, sample in iter_unpack(">HH", raw):
        if len(values) + run > count:
            raise FormatError("height run exceeds the declared dimensions")
        values.extend(repeat(sample, run))
    if len(values) != count:
        raise FormatError("height runs do not fill the declared dimensions")
    return HeightGrid(side, "RLE u16", start, values)


def height_memory(payload: bytes) -> HeightGrid:
    """Read the first grid of a HF_eHFMem resource, not its animation data."""
    endian = _require_endian(payload)
    start = 0xd0
    if len(payload) < start:
        raise FormatError("truncated HF_eHFMem")
    size, _, _, side = unpack_from(endian + "4I", payload, 0xc0)
    if not side or size != 2 * side * side or size > len(payload) - start:
        raise FormatError("unsupported HF_eHFMem dimensions")
    # The editor's memory grid is big-endian even inside Windows resources.
    return HeightGrid(side, "raw BE u16", start, _samples(memoryview(payload)[start:start + size], ">"))


@dataclass(frozen=True, slots=True)
class Triangle:
    vertex_indices: tuple[int, int, int]
    normal_indices: tuple[int, int, int]
    uv_or_color_words: tuple[int, int, int]
    face_normal: tuple[float, float, float]
    tail_words: tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class TriangleMesh:
    payload: bytes
    endian: str
    vertex_count: int
    normal_count: int
    triangle_count: int
    uv_count: int
    vertex_offset: int
    normal_offset: int
    uv_offset: int
    triangle_offset: int
    bounds_min: tuple[float, float, float]
    bounds_max: tuple[float, float, float]

    def vertices(self) -> Iterator[tuple[float, float, float]]:
        return iter_unpack(self.endian + "3d", memoryview(self.payload)[self.vertex_offset:self.normal_offset])

    def normals(self) -> Iterator[tuple[float, float, float]]:
        return iter_unpack(self.endian + "3d", memoryview(self.payload)[self.normal_offset:self.uv_offset])

    def uvs(self) -> Iterator[tuple[float, float]]:
        return iter_unpack(self.endian + "2f", memoryview(self.payload)[self.uv_offset:self.triangle_offset])

    def triangles(self) -> Iterator[Triangle]:
        record = Struct(self.endian + "9I3d4I")
        for words in record.iter_unpack(memoryview(self.payload)[self.triangle_offset:]):
            yield Triangle(words[:3], words[3:6], words[6:9], words[9:12], words[12:])


def triangle_mesh(payload: bytes) -> TriangleMesh:
    """Read the array layout of a C3dTriMeshType2 version-2 mesh."""
    endian = _require_endian(payload)
    vertices = 0x35c
    if len(payload) < vertices:
        raise FormatError("truncated C3dTriMeshType2")
    version, points, normals, faces, uvs = unpack_from(endian + "5I", payload, 0x280)
    normal_offset = vertices + points * 24
    uv_offset = normal_offset + normals * 24
    triangle_offset = uv_offset + uvs * 8
    if version != 2 or len(payload) != triangle_offset + faces * 76:
        raise FormatError("unsupported C3dTriMeshType2 array layout")
    minimum = unpack_from(endian + "3d", payload, 0x294)
    maximum = unpack_from(endian + "3d", payload, 0x2ac)
    return TriangleMesh(payload, endian, points, normals, faces, uvs, vertices, normal_offset, uv_offset,
                        triangle_offset, minimum, maximum)
