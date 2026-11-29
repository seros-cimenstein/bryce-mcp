"""Edit ordinary little-endian Bryce 3.0 scenes without discarding opaque resources."""

from collections.abc import Sequence
from importlib.resources import files
from itertools import product
from math import atan2, cos, hypot, isfinite, isqrt, radians, sin
from pathlib import Path
from struct import Struct, pack, pack_into, unpack_from

from .container import FormatError, Resource
from .geometry import payload_endian
from .mesh import replace_obj_geometry
from .payload import Affine, HEIGHT_REFS, OBJECT_CLASSES, ResourceIndex, TORUS_REFS, TRANSFORM_REFS, tag
from .writer import ContainerWriter, _encode_name

_TEMPLATE = "prototypes.br3"
_MEMBER = Struct("<4s4sII")
_U32 = Struct("<I")
_UI_UNITS = 10.24
# c14's presets and c15's Director dialog use this double for crane angles.
_CAMERA_RAD_PER_DEG = 0.01745329251994
# c12's 35 and c15's 49 FOV both use single-precision pi divided by 180.
_CAMERA_FOV_RAD_PER_DEG = 3.1415927410125732 / 180.0
_OBJECT_TAGS = {name: tags for tags, name in OBJECT_CLASSES.items() if tags[0] != b"camr"}
_OBJECT_LISTS = ("C3dRootObjList", "C3dObjList")
_OWNED_REFS = {
    "C3dHeightField": HEIGHT_REFS,
    "C3dTorusType": TORUS_REFS,
    "C3dConeLight": ((0x2b0, "Light_C"), (0x2b4, "Light_Int"), (0x34c, "ConL_eFallOff")),
    "C3dSphereLight": ((0x2b0, "Light_C"), (0x2b4, "Light_Int")),
    "C3dBaseMaterial": tuple((o, "Mat_e") for o in range(0x384, 0x3d0, 4)),
    "C3dBaseCamera": tuple((o, "Cam_e") for o in range(0x30c, 0x328, 4)),
}
# Root texture, five RGB channels, and seven scalar sources; HT density has no source block.
_MATERIAL_SOURCES = (
    0x110, 0x148, 0x180, 0x1b8, 0x1f0, 0x228,
    0x250, 0x278, 0x2a0, 0x2c8, 0x2f0, 0x318, 0x340,
)
# Sky value, reference, property class suffix, and type.
_SKY = {
    "sky_level": (0x110, 0x1fc, "SkyLevel", "d"),
    "cumulus_rgb": (0x118, 0x200, "CumulusC", "3f"),
    "cirrus_rgb": (0x124, 0x204, "CirrusC", "3f"),
    "cloud_cover": (0x140, 0x210, "Cover", "d"),
    "cloud_amplitude": (0x148, 0x214, "Amplitude", "d"),
    "cloud_frequency": (0x150, 0x218, "Frequency", "d"),
    "base_rgb": (0x170, 0x21c, "BaseC", "3f"),
    "horizon_rgb": (0x17c, 0x220, "HorizontC", "3f"),
    "dome_rgb": (0x188, 0x224, "DomeC", "3f"),
    "default_rgb": (0x194, 0x228, "DefaultC", "3f"),
    "shadow_intensity": (0x1a0, 0x22c, "ShadowInt", "d"),
    "ambient_rgb": (0x1a8, 0x230, "AmbientC", "3f"),
    "ambient_intensity": (0x1b4, 0x234, "AmbientInt", "d"),
    "haze_rgb": (0x1bc, 0x238, "HazeC", "3f"),
    "haze_amount": (0x1c8, 0x23c, "HazeAmount", "d"),
    "fog_rgb": (0x1d0, 0x240, "FogC", "3f"),
    "fog_thickness": (0x1dc, 0x244, "FogThick", "d"),
    "fog_amount": (0x1e4, 0x248, "FogAmount", "d"),
    "moon_phase_angle": (0x2a8, 0x24c, "MoonPhAng", "d"),
    "moon_phase_es": (0x2b0, 0x250, "MoonPhES", "d"),
    "moon_phase_ta": (0x2b8, 0x254, "MoonPhTA", "d"),
    "moon_phase_hardness": (0x2c0, 0x258, "MoonPhHard", "d"),
    "max_illumination_scale": (0x2d0, 0x260, "MaxIllScl", "d"),
    "link_color_blend": (0x2d8, 0x264, "LinkColBl", "d"),
    "link_value_blend": (0x2e0, 0x268, "LinkValBl", "d"),
    "primary_ring_width": (0x2f0, 0x270, "RingPriWid", "d"),
    "secondary_ring_width": (0x2f8, 0x274, "RingSecWid", "d"),
    "rainbow_visibility": (0x308, 0x27c, "RBowVisi", "d"),
    "primary_rainbow_width": (0x310, 0x280, "RBowPriWid", "d"),
    "secondary_rainbow_width": (0x318, 0x284, "RBowSecWid", "d"),
    "visible_air_density": (0x340, 0x298, "VisiAirDen", "d"),
    "wind_direction": (0x348, 0x29c, "WindDir", "d"),
    "wind_speed": (0x350, 0x2a0, "WindSpeed", "d"),
    "wind_turbulence": (0x358, 0x2a4, "WindTurb", "d"),
}

_Vec = tuple[float, float, float]
_Item = tuple[str, Resource]


def _vector(values: Sequence[float], label: str) -> _Vec:
    x, y, z = map(float, values)
    if not all(map(isfinite, (x, y, z))):
        raise ValueError(f"{label} must contain finite values")
    return x, y, z


def _rgb(values: Sequence[float]) -> _Vec:
    rgb = _vector(values, "RGB")
    if any(not 0.0 <= value <= 1.0 for value in rgb):
        raise ValueError("RGB channels must be in [0, 1]")
    return rgb


def _cross(a: _Vec, b: _Vec) -> _Vec:
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def _dot(a: _Vec, b: _Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _inverse_point(a: Affine, point: _Vec) -> _Vec | None:
    """Solve for the input point of an affine, or return None for a singular basis."""
    x, y, z = a.x_basis, a.y_basis, a.z_basis
    yz = _cross(y, z)
    det = _dot(x, yz)
    if abs(det) <= 1e-12 * hypot(*x) * hypot(*y) * hypot(*z):
        return None
    p = tuple(v - t for v, t in zip(point, a.translation))
    return _dot(p, yz) / det, _dot(p, _cross(z, x)) / det, _dot(p, _cross(x, y)) / det


def _rotation(angles: _Vec) -> tuple[tuple[_Vec, _Vec, _Vec], tuple[float, float, float, float]]:
    """Rz Ry Rx basis columns and Bryce's inverse-sign orientation quaternion."""
    x, y, z = angles
    sx, sy, sz = sin(x), sin(y), sin(z)
    cx, cy, cz = cos(x), cos(y), cos(z)
    axes = ((cz * cy, sz * cy, -sy), (cz * sy * sx - sz * cx, sz * sy * sx + cz * cx, cy * sx),
            (cz * sy * cx + sz * sx, sz * sy * cx - cz * sx, cy * cx))
    sx, sy, sz = sin(x * 0.5), sin(y * 0.5), sin(z * 0.5)
    cx, cy, cz = cos(x * 0.5), cos(y * 0.5), cos(z * 0.5)
    quat = (cx * sy * sz - sx * cy * cz, -cx * sy * cz - sx * cy * sz,
            sx * sy * cz - cx * cy * sz, cx * cy * cz + sx * sy * sz)
    return axes, quat


def _has_texture_source(data: bytes, offset: int) -> bool:
    return any(tag(data, offset + shift, "<") in (b"brtx", b"pctx") for shift in (0, 8, 16))


class SceneEditor:
    """High-level edits over a shipped Bryce-saved scene or another LE template."""

    def __init__(self, template: str | Path | bytes | None = None):
        if template is None:
            original = files(__package__).joinpath("templates", _TEMPLATE).read_bytes()
        elif isinstance(template, bytes):
            original = template
        else:
            original = Path(template).read_bytes()
        self.container = ContainerWriter(original)
        self._refresh_index()
        self._root = self._find("C3dRootObjList")[1]
        self._read(self._root)

    def _refresh_index(self) -> None:
        classes = self.container.classes()
        self._items = tuple((group.name, item) for group in classes for item in group.resources)
        self._index = ResourceIndex(classes)

    def _find(self, class_name: str = "", name: str | None = None) -> _Item:
        hits = [(kind, item) for kind, item in self._items
                if (kind == class_name if class_name else kind in _OBJECT_TAGS)
                and (name is None or item.name.casefold() == name.casefold())]
        if len(hits) != 1:
            raise ValueError(f"{name or class_name!r}: expected exactly one resource, found {len(hits)}")
        return hits[0]

    def _material_of(self, obj: Resource) -> _Item | None:
        data = self._read(obj)
        if tag(data, 0x114, "<") == b"base":
            return self._linked(data, 0x118, "C3dBaseMaterial")
        return None

    def has_textured_material(self, name: str) -> bool:
        """Return whether the object's material has a recognized texture source."""
        _, obj = self._find(name=name)
        material = self._material_of(obj)
        if material is None:
            return False
        data = self._read(material[1])
        return any(_has_texture_source(data, offset) for offset in _MATERIAL_SOURCES)

    def _check_new_name(self, name: str, except_slot: int = -1) -> bytes:
        raw = _encode_name(name, 32)
        if not name or any(kind in _OBJECT_TAGS and r.id != except_slot and r.name.casefold() == name.casefold()
                           for kind, r in self._items):
            raise ValueError(f"empty or duplicate object name {name!r}")
        return raw

    def _read(self, item: Resource) -> bytes:
        data = self.container.payload(item.id)
        if data is None or payload_endian(data) != "<":
            raise FormatError(f"slot {item.id} is not an ordinary little-endian Bryce payload")
        return data

    def _lookup(self, token: int, expected: str) -> _Item:
        item = self._index.lookup(token, expected)
        if item is None:
            raise FormatError(f"cannot resolve {expected} token 0x{token:08x}")
        return item

    def _linked(self, data: bytes | bytearray, offset: int, expected: str) -> _Item | None:
        token, = _U32.unpack_from(data, offset)
        return self._lookup(token, expected) if token else None

    def _patch_copy(self, item: Resource, data: bytes, offset: int, value: bytes,
                    link: int, expected: str, property_offset: int = 0xc0) -> None:
        linked = self._linked(data, link, expected)
        if linked is not None:
            self._read(linked[1])
            self.container.patch_slot(linked[1].id, property_offset, value)
        self.container.patch_slot(item.id, offset, value)

    def _members(self, data: bytes):
        if len(data) < 12 or len(data) != 12 + _MEMBER.size * _U32.unpack_from(data, 8)[0]:
            raise FormatError("unrecognized Bryce object-list layout")
        for offset in range(12, len(data), _MEMBER.size):
            family, kind, token, extra = _MEMBER.unpack_from(data, offset)
            expected = OBJECT_CLASSES.get((family[::-1], kind[::-1]))
            if expected is None:
                raise FormatError(f"unknown Bryce object-list type {family[::-1]!r}/{kind[::-1]!r}")
            yield offset, self._lookup(token, expected), extra

    def _links(self, node: _Item, data: bytes):
        kind, item = node
        if kind in _OBJECT_LISTS:
            for offset, child, _ in self._members(data):
                yield offset + 8, child
            return
        refs = _OWNED_REFS.get(kind, ())
        if kind in _OBJECT_TAGS or kind == "C3dBaseCamera":
            # A missing 'base' tag on a group or camera also omits the material link.
            refs += TRANSFORM_REFS if tag(data, 0x114, "<") == b"base" else TRANSFORM_REFS[1:]
            children = self._index.lookup(item.opaque_word, "C3dObjList")
            if children is not None:
                yield None, children  # Same token as the owner; no separate field.
        for offset, expected in refs:
            if offset + _U32.size <= len(data) and (linked := self._linked(data, offset, expected)):
                yield offset, linked

    def _branch(self, node: _Item, *, material: _Item | None = None) -> dict[int, tuple[_Item, bytes, tuple]]:
        branch = {}
        pending = [node]
        while pending:
            current = pending.pop()
            item = current[1]
            if item.id in branch:
                continue
            data = self._read(item)
            links = tuple(self._links(current, data))
            if material is not None and item.id == node[1].id:
                links = ((0x118, material), *(link for link in links if link[0] != 0x118))
            branch[item.id] = current, data, links
            pending.extend(child for _, child in links)
        return branch

    def _clone_branch(self, source: _Item, new_name: str | None = None, *, material: _Item | None = None) -> Resource:
        branch = self._branch(source, material=material)
        by_token = {}
        for (_, item), _, _ in branch.values():
            if item.opaque_word not in by_token:
                by_token[item.opaque_word] = self.container.new_token()
        occupied = {item.name.casefold() for kind, item in self._items if kind in _OBJECT_TAGS}
        if new_name is not None:
            occupied.add(new_name.casefold())
        copies = {}
        # Keep the usual order (materials and properties before object records).
        for key in sorted(branch):
            (kind, item), original, links = branch[key]
            name = item.name
            data = bytearray(original)
            if kind in _OBJECT_TAGS:
                if item.id == source[1].id:
                    name = new_name if new_name is not None else name
                elif name:
                    base = f"{new_name} / {name}"
                    name = base[:31]
                    suffix = 2
                    while name.casefold() in occupied:
                        ending = f" {suffix}"
                        name = base[:31 - len(ending)] + ending
                        suffix += 1
                    occupied.add(name.casefold())
                data[8:40] = _encode_name(name, 32)
            for offset, (_, child) in links:
                if offset is not None:
                    _U32.pack_into(data, offset, by_token[child.opaque_word])
            if kind == "C3dObjList":
                for offset, child, extra in self._members(original):
                    if extra == child[1].opaque_word:
                        _U32.pack_into(data, offset + 12, by_token[extra])
            copies[key] = self.container.add_resource(kind, name, data, self.container.payload(item.auxiliary_id),
                                                      token=by_token[item.opaque_word], source_record=item.raw)
        return copies[source[1].id]

    def clone_object(self, src_name: str, new_name: str, *, material_from: str | None = None) -> Resource:
        """Clone an object and its owned records, optionally copying another object's material."""
        self._check_new_name(new_name)
        source = self._find(name=src_name)
        material = None
        if material_from is not None:
            _, donor = self._find(name=material_from)
            material = self._material_of(donor)
            if material is None or tag(self._read(source[1]), 0x114, "<") != b"base":
                raise FormatError(f"cannot use the material of {material_from!r} on {src_name!r}")
        root = bytearray(self._read(self._root))
        clone = self._clone_branch(source, new_name, material=material)
        family, kind = _OBJECT_TAGS[source[0]]
        _U32.pack_into(root, 8, _U32.unpack_from(root, 8)[0] + 1)
        root.extend(_MEMBER.pack(family[::-1], kind[::-1], clone.opaque_word, 0))
        self.container.replace_slot(self._root.id, root)
        self._refresh_index()
        return clone

    def rename_object(self, name: str, new_name: str) -> None:
        _, item = self._find(name=name)
        raw = self._check_new_name(new_name, item.id)
        self._read(item)
        self.container.rename_resource(item.id, new_name)
        self.container.patch_slot(item.id, 8, raw)
        self._refresh_index()

    def delete_object(self, name: str) -> None:
        """Detach an object and delete the decoded owned branch where it is no longer shared."""
        target = self._find(name=name)
        candidates = self._branch(target)
        retained = set()
        pending = []
        for node in self._items:
            kind, item = node
            if kind in _OBJECT_LISTS:
                data = self._read(item)
                members = list(self._members(data))
                kept = [offset for offset, child, _ in members if child[1].id != target[1].id]
                if len(kept) != len(members):
                    self.container.replace_slot(item.id, data[:8] + _U32.pack(len(kept)) + b"".join(
                        data[o:o + _MEMBER.size] for o in kept))
            if item.id not in candidates and kind in (*_OBJECT_LISTS, *_OBJECT_TAGS, *_OWNED_REFS):
                pending.extend(child[1].id for _, child in self._links(node, self._read(item))
                               if child[1].id in candidates)
        while pending:
            ident = pending.pop()
            if ident not in retained:
                retained.add(ident)
                pending.extend(child[1].id for _, child in candidates[ident][2])
        for ident in candidates.keys() - retained:
            self.container.remove_resource(ident)
        self._refresh_index()

    def _bounds(self, node: _Item, data: bytes, ancestors: frozenset[int] = frozenset()) -> tuple[_Vec, _Vec]:
        kind, item = node
        if kind == "C3dHeightField":
            side = _U32.unpack_from(data, 0x2e0)[0] / 2
            radii = (side, 32767.5, side)
        elif kind == "C3dPlane":
            radii = (10.0, 0.0, 10.0)
        elif kind == "C3dSquare":
            radii = (1.0, 0.0, 1.0)
        elif kind == "C3dTorusType":
            minor, major = unpack_from("<2d", data, 0x284)
            radii = (major + minor, minor, major + minor)
        elif kind == "C3dTriMeshType2":
            return unpack_from("<3d", data, 0x294), unpack_from("<3d", data, 0x2ac)
        elif kind in ("C3dCube", "C3dPyramid"):
            # Their first-map scale is 2, unlike the radius-1 sphere.
            radii = (0.5, 0.5, 0.5)
        elif kind == "C3dGroupType":
            child_list = self._index.lookup(item.opaque_word, "C3dObjList")
            if child_list is None or item.id in ancestors:
                raise FormatError(f"missing or cyclic child bounds for {item.name!r}")
            corners = []
            for _, child, _ in self._members(self._read(child_list[1])):
                child_data = self._read(child[1])
                lo, hi = self._bounds(child, child_data, ancestors | {item.id})
                a, b = (Affine.read(child_data, "<", o) for o in (0x11c, 0x17c))
                corners.extend(b.apply(a.apply(p)) for p in product(*zip(lo, hi)))
            if not corners:
                raise FormatError(f"cannot resize empty group {item.name!r}")
            return tuple(map(min, zip(*corners))), tuple(map(max, zip(*corners)))
        else:
            radii = (1.0, 1.0, 1.0)
        return tuple(-x for x in radii), radii

    def set_object_transform(self, name: str, position: Sequence[float] | None = None,
                             size: Sequence[float] | float | None = None,
                             rotation_deg: Sequence[float] | None = None) -> None:
        """Set position and local-axis size in Bryce units, and Euler XYZ rotation in degrees."""
        node = self._find(name=name)
        item = node[1]
        data = self._read(item)
        a, b = (Affine.read(data, "<", o) for o in (0x11c, 0x17c))
        dest = (tuple(x / _UI_UNITS for x in _vector(position, "position"))
                if position is not None else b.apply(a.translation))
        moved = _inverse_point(b, dest) if position is not None else None
        origin = moved if moved is not None else a.translation
        scales = b.scale()
        new_scales = scales
        new_quat = None
        axes = (b.x_basis, b.y_basis, b.z_basis)
        if size is not None:
            dims = _vector((size,) * 3 if isinstance(size, (int, float)) else size, "size")
            lower, upper = self._bounds(node, data)
            spans = tuple(hi - lo for lo, hi in zip(lower, upper))
            # Project geometry bounds through the intrinsic map before sizing
            # the second map. A torus, for example, swaps the Y and Z axes.
            base = (sum(abs(v) * span for v, span in zip(row, spans)) * _UI_UNITS
                    for row in zip(a.x_basis, a.y_basis, a.z_basis))
            new_scales = []
            for value, unit, old in zip(dims, base, scales):
                if value < 0 or (unit == 0 and value != 0):
                    raise ValueError("size must be nonnegative and zero on a degenerate geometry axis")
                new_scales.append(value / unit if unit else old)
        if rotation_deg is not None:
            if b.euler_degrees() is None and all(scales):
                raise FormatError("cannot replace rotation of a sheared or reflected object")
            directions, new_quat = _rotation(tuple(map(radians, _vector(rotation_deg, "rotation"))))
            axes = tuple(tuple(value * scale for value in axis) for axis, scale in zip(directions, new_scales))
        elif size is not None:
            if not all(old or not new for old, new in zip(scales, new_scales)):
                raise ValueError("supply rotation to resize a zero-scale basis")
            axes = tuple(tuple(value * new / old for value in axis) if old else axis
                         for axis, old, new in zip(axes, scales, new_scales))
        if position is not None and origin != a.translation:
            self._patch_copy(item, data, 0x164, pack("<3d", *origin), 0x1fc, "Obj_eOrigin")
        if rotation_deg is not None or size is not None:
            self.container.patch_slot(item.id, 0x17c, pack("<9d", *(x for axis in axes for x in axis)))
        if size is not None and (linked := self._linked(data, 0x1f4, "Obj_eScale")):
            self.container.patch_slot(linked[1].id, 0xc0, pack("<3d", *new_scales))
        if new_quat is not None and (linked := self._linked(data, 0x1f0, "Obj_eOrient")):
            self.container.patch_slot(linked[1].id, 0xc0, pack("<4d", *new_quat))
        # Position-only edits that solved for the first translation need no second-map edit.
        if rotation_deg is not None or size is not None or (position is not None and moved is None):
            transformed = Affine(*axes, (0.0, 0.0, 0.0)).apply(origin)
            translation = tuple(x - y for x, y in zip(dest, transformed))
            self._patch_copy(item, data, 0x1c4, pack("<3d", *translation), 0x1ec, "Obj_ePosition")

    def set_heightfield(self, name: str, grid) -> None:
        """Replace a square uint16 height grid (2-D NumPy or flat array('H'))."""
        import numpy as np

        values = np.asarray(grid)
        if values.ndim == 1:
            side = isqrt(values.size)
            if side * side == values.size:
                values = values.reshape(side, side)
        if (values.ndim != 2 or values.shape[0] != values.shape[1] or values.shape[0] not in (128, 256, 512)
                or values.dtype.kind != "u" or values.dtype.itemsize != 2):
            raise ValueError("height grid must be uint16 and 128×128, 256×256, or 512×512")
        side = values.shape[0]
        _, item = self._find("C3dHeightField", name)
        data = self._read(item)
        old_side = _U32.unpack_from(data, 0x2e0)[0]
        linked = self._linked(data, 0x2f4, "HF_eHFMem")
        memory = self._read(linked[1]) if linked is not None else None
        if memory is not None:
            previous_size, _, _, previous_side = unpack_from("<4I", memory, 0xc0)
            if not previous_side or previous_size != 2 * previous_side ** 2 or len(memory) < 0xd0 + previous_size:
                raise FormatError("invalid HF_eHFMem grid prefix")
            suffix = memory[0xd0 + previous_size:]
            if previous_side != side and suffix:
                raise FormatError("cannot change resolution of an animated HF_eHFMem grid")
            prefix = bytearray(memory[:0xd0])
        else:
            suffix = b""
            prefix = bytearray(0xd0)
            pack_into("<3I", prefix, 0, 1, 1, 1)
        pack_into("<I", prefix, 0xc0, 2 * side * side)
        pack_into("<I", prefix, 0xcc, side)
        prefix.extend(values.astype(">u2", copy=False).tobytes())
        prefix.extend(suffix)
        header = bytearray(data[:0x384])
        if side != old_side:
            if old_side not in (128, 256, 512):
                raise FormatError(f"unrecognized source heightfield side {old_side}")
            # Bryce's terrain coordinates span N units; preserve the object's UI footprint.
            for offset in (0x11c, 0x14c):  # First-map X and Z basis columns.
                basis = unpack_from("<3d", data, offset)
                pack_into("<3d", header, offset, *(x * old_side / side for x in basis))
            radius = side / 2 + 0.01
            for offset, value in ((0x288, -radius), (0x298, -radius), (0x2a0, radius), (0x2b0, radius)):
                pack_into("<d", header, offset, value)
        pack_into("<I", header, 0x2e0, side)
        pack_into("<2I", header, 0x2e8, 0, 0)  # Raw, not RLE.
        if linked is None:
            added = self.container.add_resource("HF_eHFMem", "", prefix)
            _U32.pack_into(header, 0x2f4, added.opaque_word)
            self._refresh_index()
        else:
            self.container.replace_slot(linked[1].id, prefix)
        header.extend(values.astype("<u2", copy=False).tobytes())
        self.container.replace_slot(item.id, header)

    def set_mesh(self, name: str, obj_path: str | Path) -> None:
        """Replace a triangle-mesh object's geometry with a Wavefront OBJ."""
        _, item = self._find("C3dTriMeshType2", name)
        self.container.replace_slot(item.id, replace_obj_geometry(self._read(item), obj_path))

    def set_sun_direction(self, vec: Sequence[float]) -> None:
        """Normalize and write the sun vector into both serialized copies."""
        _, sun = self._find("C3dSunLight")
        vector = _vector(vec, "sun direction")
        length = hypot(*vector)
        if not length:
            raise ValueError("sun direction cannot be zero")
        self._patch_copy(sun, self._read(sun), 0x35c, pack("<3d", *(x / length for x in vector)),
                         0x37c, "SunL_eSunVctr")

    def set_sky(self, **fields: float | Sequence[float]) -> None:
        """Set sky channels in stored units; base or horizon RGB selects Custom Sky."""
        _, sky = self._find("C3dBaseSky")
        data = self._read(sky)
        patches = []
        for name, value in fields.items():
            try:
                offset, link, prop, fmt = _SKY[name]
            except KeyError:
                raise ValueError(f"unknown Bryce sky property {name!r}") from None
            vals = _rgb(value) if fmt == "3f" else (float(value),)
            if not all(map(isfinite, vals)):
                raise ValueError(f"non-finite sky property {name!r}")
            patches.append((offset, pack("<" + fmt, *vals), link, "Sky_e" + prop))
        for offset, value, link, prop in patches:
            self._patch_copy(sky, data, offset, value, link, prop)
        if "base_rgb" in fields or "horizon_rgb" in fields:
            flags, = _U32.unpack_from(data, 0x10c)
            # c14 / c16 / c17: Soft Sky 3, Custom Sky 9, Atmosphere Off 0.
            self.container.patch_slot(sky.id, 0x10c, _U32.pack((flags & ~0xf) | 9))

    def set_camera(self, name: str = "perspective", position: Sequence[float] | None = None,
                   rotation_deg: Sequence[float] | None = None, fov_deg: float | None = None,
                   *, look_at: Sequence[float] | None = None, scene_position: bool = False) -> None:
        """Set dialog values, or use a scene-space eye for look_at / scene_position."""
        _, camera = self._find("C3dBaseCamera", name)
        data = self._read(camera)
        if fov_deg is not None and not 0 < fov_deg < 180:
            raise ValueError("camera FOV must be between 0 and 180 degrees")
        eye_ui = _vector(position, "camera position") if position is not None else None
        first = Affine.read(data, "<", 0x11c)
        second = Affine.read(data, "<", 0x17c)
        optical = scene_position or look_at is not None
        eye = tuple(x / _UI_UNITS for x in eye_ui) if eye_ui is not None else None
        if optical and eye is None and (rotation_deg is not None or look_at is not None):
            eye = second.apply(first.translation)

        axes = (second.x_basis, second.y_basis, second.z_basis)
        if look_at is not None:
            if rotation_deg is not None:
                raise ValueError("camera look_at and rotation_deg are mutually exclusive")
            target = _vector(look_at, "camera target")
            # +Z is camera-forward; positive UI pitch lowers that axis.
            dx, dy, dz = (end / _UI_UNITS - start for end, start in zip(target, eye))
            if dx == dy == dz == 0:
                raise ValueError("camera position and look_at must differ")
            pitch, yaw, roll = atan2(-dy, hypot(dx, dz)), atan2(dx, dz), 0.0
        elif rotation_deg is not None:
            pitch, yaw, roll = (v * _CAMERA_RAD_PER_DEG for v in _vector(rotation_deg, "camera rotation"))
        if rotation_deg is not None or look_at is not None:
            # The saved second basis is the unbanked crane; bank is separate.
            angles = (pitch, yaw, 0.0)
            axes, _ = _rotation(angles)
            self._patch_copy(camera, data, 0x284, pack("<3d", *angles), 0x30c, "Cam_eCraOrient")
            bank = pack("<d", -roll)
            bank_token, = _U32.unpack_from(data, 0x310)
            if bank_token and self._index.lookup(bank_token, "Cam_eCorpOrient") is not None:
                # This variant's link is a quaternion, not a bank scalar.
                self.container.patch_slot(camera.id, 0x2cc, bank)
            else:
                self._patch_copy(camera, data, 0x2cc, bank, 0x310, "Cam_eBank")
            self.container.patch_slot(camera.id, 0x17c, pack("<9d", *(x for axis in axes for x in axis)))
        if eye is not None:
            if optical:
                # Preserve Director's local trackball offset but place the composed eye here.
                offset = Affine(*axes, (0.0, 0.0, 0.0)).apply(first.translation)
                eye = tuple(v - shift for v, shift in zip(eye, offset))
            self._patch_copy(camera, data, 0x1c4, pack("<3d", *eye), 0x1ec, "Obj_ePosition")
        if fov_deg is not None:
            self._patch_copy(camera, data, 0x2d4, pack("<d", fov_deg * _CAMERA_FOV_RAD_PER_DEG),
                             0x314, "Cam_eFOV")

    def _editable_material(self, name: str) -> Resource:
        _, obj = self._find(name=name)
        material = self._material_of(obj)
        if material is None:
            raise FormatError(f"{name!r} has no material")
        item = material[1]
        shared = any(kind in _OBJECT_TAGS and other.id != obj.id and
                     _U32.unpack_from(self._read(other), 0x118)[0] == item.opaque_word for kind, other in self._items)
        if shared:
            item = self._clone_branch(material)
            self.container.patch_slot(obj.id, 0x118, _U32.pack(item.opaque_word))
            self._refresh_index()
        return item

    def set_material_diffuse(self, name: str, rgb: Sequence[float]) -> None:
        """Set constant diffuse RGB, copying a shared material before editing."""
        value = pack("<3f", *_rgb(rgb))
        item = self._editable_material(name)
        self._set_constant_channel(item, self._read(item), 0x12c, value, 0x384, "Mat_eDiffuseC")

    def _set_constant_channel(self, item: Resource, data: bytes, offset: int, value: bytes,
                              link: int, kind: str) -> None:
        self._patch_copy(item, data, offset, value, link, kind, 0xdc)
        # The inline source block is three FourCC/token pairs and a selector.
        # A constant channel has all four fields zero.
        source = offset + (0x1c if len(value) == 12 else 0xc)
        if _has_texture_source(data, source):
            self.container.patch_slot(item.id, source, b"\0" * 0x1c)

    def set_material_optics(self, name: str, *, transparency: float | None = None,
                            reflection: float | None = None, specular: float | None = None) -> None:
        """Set constant material channels in [0, 1]; omitted channels are preserved."""
        channels = (("transparency", transparency, 0x2bc, 0x3a4, "Mat_eTrans"),
                    ("reflection", reflection, 0x2e4, 0x3a8, "Mat_eReflect"),
                    ("specular", specular, 0x294, 0x3a0, "Mat_eSpecular"))
        for label, amount, _, _, _ in channels:
            if amount is not None and not 0 <= amount <= 1:
                raise ValueError(f"{label} must be in [0, 1]")
        if transparency is None and reflection is None and specular is None:
            return

        item = self._editable_material(name)
        data = self._read(item)
        for _, amount, offset, link, kind in channels:
            if amount is not None:
                self._set_constant_channel(item, data, offset, pack("<f", amount), link, kind)
        if transparency is not None:
            tint = 1.0 if transparency > 0 else 0.0
            self._set_constant_channel(item, data, 0x20c, pack("<3f", tint, tint, tint), 0x394, "Mat_eTransC")

    def to_bytes(self) -> bytes:
        return self.container.to_bytes()

    def write(self, path: str | Path) -> None:
        self.container.write(path)
