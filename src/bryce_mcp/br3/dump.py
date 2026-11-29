"""Dump the Bryce 3D 3.0 resource directory and known object payloads."""

import argparse
from collections.abc import Iterable, Sequence
from math import degrees
from struct import calcsize, unpack_from
import sys

from .container import FormatError, Resource, Scene, load
from .geometry import height_grid, height_memory, payload_endian, triangle_mesh
from .payload import (
    CAMERA_FIELDS,
    MATERIAL_FIELDS,
    HEIGHT_REFS,
    OBJECT_CLASSES,
    SKY_FIELDS,
    SUN_FIELDS,
    TORUS_REFS,
    TRANSFORM_REFS,
    Affine,
    ResourceIndex,
    property_field,
    tag,
)

_PARENT_FIELDS = {
    "C3dBaseCamera": (808, CAMERA_FIELDS), "C3dBaseSky": (1344, SKY_FIELDS),
    "C3dSunLight": (896, SUN_FIELDS), "C3dBaseMaterial": (976, MATERIAL_FIELDS),
}
_PARENT_REFS = {
    "C3dBaseCamera": tuple((offset, "Cam_e") for offset in range(0x30c, 0x328, 4)),
    "C3dBaseSky": ((0x1f4, "C3dTexture"), (0x1f8, "C3dTexture")) +
    tuple((offset, "Sky_e") for offset in range(0x1fc, 0x2a8, 4)),
    "C3dSunLight": ((0x374, "SunL_eDiscClr"), (0x378, "SunL_eHaloClr"), (0x37c, "SunL_eSunVctr")),
    "C3dBaseMaterial": tuple((offset, "Mat_e") for offset in range(0x384, 0x3d0, 4)),
}


def _field(label: str, value: object) -> None:
    print(f"      {label}: {value}")


def _value(payload: bytes, endian: str, offset: int, fmt: str) -> object:
    values = unpack_from(endian + fmt, payload, offset)
    return values[0] if len(values) == 1 else values


def _target(token: int, index: ResourceIndex, expected: str = "") -> str:
    destination = index.lookup(token, expected)
    if destination is None:
        return f"unresolved token 0x{token:08x}"
    name, item = destination
    return f"{name} {item.name!r} (id={item.id}, token=0x{token:08x})"


def _references(payload: bytes, endian: str, index: ResourceIndex,
                fields: Iterable[tuple[int, str]]) -> None:
    for offset, expected in fields:
        token, = unpack_from(endian + "I", payload, offset)
        if token:
            _field(f"reference +0x{offset:x} [{expected}]", _target(token, index, expected))


def _objects(payload: bytes, endian: str, index: ResourceIndex) -> None:
    if len(payload) < 12:
        raise FormatError("truncated object list")
    count, = unpack_from(endian + "I", payload, 8)
    if len(payload) != 12 + count * 16:
        raise FormatError("unsupported object list layout")
    for i in range(count):
        offset = 12 + i * 16
        family = tag(payload, offset, endian)
        kind = tag(payload, offset + 4, endian)
        token, extra = unpack_from(endian + "2I", payload, offset + 8)
        expected = OBJECT_CLASSES.get((family, kind), "")
        _field(f"member[{i}] {family!r}/{kind!r}", f"{_target(token, index, expected)}; extra=0x{extra:08x}")


def _affine(class_name: str, payload: bytes, endian: str, index: ResourceIndex) -> None:
    a, b = (Affine.read(payload, endian, offset) for offset in (0x11c, 0x17c))
    for label, matrix in (("first", a), ("second", b)):
        _field(f"{label} affine basis columns", (matrix.x_basis, matrix.y_basis, matrix.z_basis))
        _field(f"{label} affine translation", matrix.translation)
    _field("composed local-zero position (file units)", b.apply(a.translation))
    _field("second affine scale magnitudes", b.scale())
    angles = b.euler_degrees()
    if angles is not None:
        _field("second affine Euler XYZ angles (Rz Ry Rx, deg)", angles)
    if class_name == "C3dSphere" and (a.x_basis, a.y_basis, a.z_basis) == ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
        _field("sphere local-axis size (Bryce units)", tuple(scale * 20.48 for scale in b.scale()))
        _field("sphere position (Bryce units)", tuple(value * 10.24 for value in b.apply(a.translation)))
    _references(payload, endian, index, TRANSFORM_REFS)


def _geometry(class_name: str, payload: bytes, full: bool) -> None:
    if class_name == "C3dTriMeshType2":
        mesh = triangle_mesh(payload)
        _field("mesh counts", f"{mesh.vertex_count} vertices, {mesh.normal_count} normals, "
               f"{mesh.uv_count} UVs, {mesh.triangle_count} triangles")
        _field("mesh-local bounds", (mesh.bounds_min, mesh.bounds_max))
        _field("vertex/normal/UV/triangle offsets", tuple(hex(o) for o in
               (mesh.vertex_offset, mesh.normal_offset, mesh.uv_offset, mesh.triangle_offset)))
        if full:
            for kind, rows in (("vertex", mesh.vertices()), ("normal", mesh.normals()),
                               ("UV", mesh.uvs()), ("triangle", mesh.triangles())):
                for i, row in enumerate(rows):
                    _field(f"{kind}[{i}]", row)
    else:
        grid = height_grid(payload) if class_name == "C3dHeightField" else height_memory(payload)
        _field("height grid", f"{grid.side} x {grid.side}, {grid.encoding} at +0x{grid.offset:x}, "
               f"range [{min(grid.values)}, {max(grid.values)}]")
        if full:
            for row in range(grid.side):
                start = row * grid.side
                _field(f"height[{row}]", " ".join(map(str, grid.values[start:start + grid.side])))


def _payload(class_name: str, data: bytes, index: ResourceIndex, geometry: bool) -> None:
    endian = payload_endian(data)
    if endian is None:
        return
    _field("payload order", "little-endian" if endian == "<" else "big-endian")
    parent = _PARENT_FIELDS.get(class_name)
    if parent is not None and len(data) == parent[0]:
        for label, offset, fmt in parent[1]:
            _field(f"{label} +0x{offset:x}", _value(data, endian, offset, fmt))
        _references(data, endian, index, _PARENT_REFS[class_name])
    if class_name == "C3dBaseCamera" and len(data) == 808:
        _field("field of view (deg)", degrees(unpack_from(endian + "d", data, 0x2d4)[0]))
    if class_name == "C3dTorusType" and len(data) == 668:
        _field("minor/major radius (file units)", _value(data, endian, 0x284, "2d"))
        _references(data, endian, index, TORUS_REFS)
    if len(data) >= 0x200 and (
        tag(data, 0x114, endian) == b"base" or class_name in ("C3dBaseCamera", "C3dGroupType")
    ):
        _affine(class_name, data, endian, index)
    if class_name == "C3dHeightField" and len(data) >= 0x304:
        _field("inline clip bounds", _value(data, endian, 0x2d0, "2d"))
        _references(data, endian, index, HEIGHT_REFS)
    if class_name in ("C3dHeightField", "HF_eHFMem", "C3dTriMeshType2"):
        _geometry(class_name, data, geometry)
    if class_name in ("C3dObjList", "C3dRootObjList"):
        _objects(data, endian, index)
    field = property_field(class_name)
    if field is not None:
        offset, fmt = field
        if len(data) >= offset + calcsize(endian + fmt):
            _field(f"stored property +0x{offset:x}", _value(data, endian, offset, fmt))
    if class_name == "C3dBaseMaterial" or class_name.startswith("Mat_e"):
        for offset in range(0xc0, len(data) - 7, 4):
            if tag(data, offset, endian) in (b"brtx", b"pctx"):
                _references(data, endian, index, ((offset + 4, "C3dTexture"),))


def _resource(scene: Scene, index: ResourceIndex, class_name: str, resource: Resource, geometry: bool) -> None:
    data = scene.block(resource.id)
    extra = scene.block(resource.auxiliary_id)
    print(f"  id={resource.id:<5} aux={resource.auxiliary_id:<5} token=0x{resource.opaque_word:08x} "
          f"{class_name} {resource.name!r}")
    if class_name not in ("C3dRootObjList", "C3dObjList"):
        children = index.lookup(resource.opaque_word, "C3dObjList")
        if children is not None:
            _field("child list id (shared token)", children[1].id)
    if data is not None:
        try:
            _payload(class_name, data.payload, index, geometry)
        except FormatError as exc:
            _field("uninterpreted geometry or list", str(exc))
    if extra is not None:
        _field("auxiliary payload", f"{len(extra.payload)} bytes at 0x{extra.offset + 12:x}")


def dump(scene: Scene, geometry: bool = False) -> None:
    header = scene.header
    print(header.raw[:0x200].split(b"\0", 1)[0].decode("ascii", errors="replace"))
    print(f"{scene.file_size} bytes; {len(scene.pages)} directory pages; "
          f"{header.entry_count} active slots of {header.capacity}")
    print("\nDirectory pages:")
    for page in scene.pages:
        print(f"  0x{page.offset:08x}: next=0x{page.next_offset:08x}, first slot={page.first_index}, "
              f"capacity={page.entry_count}")
    print("\nActive resource directory (offsets point to 12-byte envelopes):")
    for i, entry in enumerate(scene.entries[:header.entry_count]):
        print(f"  {i:5}: offset=0x{entry.offset:08x} length={entry.length:8} flags=0x{entry.flags:08x}")
    groups = scene.classes()
    print("\nClass table (slots 16/17):")
    for i, group in enumerate(groups):
        print(f"  {i:3}: {group.name:<22} table={group.table_id:<5} header={group.header_id:<5} "
              f"instances={len(group.resources)}")
    index = ResourceIndex(groups)
    print("\nResource instances (root and group lists identify scene membership):")
    for group in groups:
        for item in group.resources:
            _resource(scene, index, group.name, item, geometry)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", help="path to a Bryce 3D 3.0 .br3 scene")
    parser.add_argument("--geometry", action="store_true", help="also print every decoded height and mesh element")
    args = parser.parse_args(argv)
    try:
        dump(load(args.file), args.geometry)
    except (OSError, FormatError) as exc:
        print(f"{args.file}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
