"""Known scalar, affine, and reference fields in ordinary resource payloads."""

from dataclasses import dataclass
from math import asin, atan2, degrees, hypot, isclose
from struct import unpack_from

from .container import Resource, ResourceClass


class ResourceIndex:
    """Resolve payload reference tokens against the original name tables."""

    def __init__(self, classes: tuple[ResourceClass, ...]):
        self.by_token: dict[int, list[tuple[str, Resource]]] = {}
        for group in classes:
            for resource in group.resources:
                if resource.opaque_word > 1:
                    self.by_token.setdefault(resource.opaque_word, []).append((group.name, resource))

    def lookup(self, token: int, expected: str = "") -> tuple[str, Resource] | None:
        matches = self.by_token.get(token, ())
        if expected:
            matches = [pair for pair in matches if pair[0].startswith(expected)]
        return matches[0] if len(matches) == 1 else None

OBJECT_CLASSES = {
    (b"camr", b"base"): "C3dBaseCamera",
    **{(b"3dob", code): f"C3d{name}" for code, name in (
        (b"cone", "Cone"), (b"cube", "Cube"), (b"cylr", "Cylinder"), (b"grou", "GroupType"),
        (b"hfld", "HeightField"), (b"path", "Path"), (b"plne", "Plane"), (b"pyra", "Pyramid"),
        (b"slab", "Slab"),
        (b"sphr", "Sphere"), (b"sqre", "Square"), (b"tmsh", "TriMeshType2"), (b"toru", "TorusType"),
    )},
    (b"lght", b"cone"): "C3dConeLight",
    (b"lght", b"cube"): "C3dCubeLight",
    (b"lght", b"sphr"): "C3dSphereLight",
}
TRANSFORM_REFS = (
    (0x118, "C3dBaseMaterial"), (0x1ec, "Obj_ePosition"), (0x1f0, "Obj_eOrient"),
    (0x1f4, "Obj_eScale"), (0x1f8, "Obj_eShear"), (0x1fc, "Obj_eOrigin"),
)
HEIGHT_REFS = (
    (0x2f0, "HF_eGradShift"), (0x2f4, "HF_eHFMem"), (0x2fc, "HF_eClipMin"), (0x300, "HF_eClipMax"),
)
TORUS_REFS = ((0x294, "Tor_eMinorRad"), (0x298, "Tor_eMajorRad"))



@dataclass(frozen=True, slots=True)
class Affine:
    x_basis: tuple[float, float, float]
    y_basis: tuple[float, float, float]
    z_basis: tuple[float, float, float]
    translation: tuple[float, float, float]

    @classmethod
    def read(cls, payload: bytes, endian: str, offset: int) -> "Affine":
        values = unpack_from(endian + "12d", payload, offset)
        return cls(values[:3], values[3:6], values[6:9], values[9:12])

    def apply(self, point: tuple[float, float, float]) -> tuple[float, float, float]:
        x, y, z = point
        return tuple(a * x + b * y + c * z + t for a, b, c, t in
                     zip(self.x_basis, self.y_basis, self.z_basis, self.translation))

    def scale(self) -> tuple[float, float, float]:
        return hypot(*self.x_basis), hypot(*self.y_basis), hypot(*self.z_basis)

    def euler_degrees(self) -> tuple[float, float, float] | None:
        # The measured sphere convention is Rz @ Ry @ Rx @ diag(scale).
        xs, ys, zs = self.scale()
        if not (xs and ys and zs):
            return None
        x = tuple(a / xs for a in self.x_basis)
        y = tuple(a / ys for a in self.y_basis)
        z = tuple(a / zs for a in self.z_basis)
        cross = (x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0])
        if not all(isclose(a, b, abs_tol=1e-7) for a, b in zip(cross, z)):
            return None  # Shears and reflections aren't represented by these angles.
        pitch_sine = max(-1.0, min(1.0, -x[2]))
        pitch = asin(pitch_sine)
        if isclose(abs(pitch_sine), 1.0, rel_tol=0.0, abs_tol=1e-12):
            roll, yaw = 0.0, atan2(-y[0], y[1])
        else:
            roll, yaw = atan2(y[2], z[2]), atan2(x[1], x[0])
        return degrees(roll), degrees(pitch), degrees(yaw)


# Field labels refer to names found in the resource class tables. Inline offsets
# are correlated against the separately serialized properties (see format notes).
CAMERA_FIELDS = (
    ("crane orientation", 0x284, "3d"), ("bank (rad)", 0x2cc, "d"),
    ("field of view (rad)", 0x2d4, "d"), ("pan X", 0x2ec, "d"),
    ("pan Y", 0x2f4, "d"), ("zoom X", 0x2fc, "d"), ("zoom Y", 0x304, "d"),
)
SKY_FIELDS = (
    ("sky level", 0x110, "d"), ("cumulus RGB", 0x118, "3f"), ("cirrus RGB", 0x124, "3f"),
    ("cloud cover", 0x140, "d"), ("cloud amplitude", 0x148, "d"), ("cloud frequency", 0x150, "d"),
    ("base RGB", 0x170, "3f"), ("horizon RGB", 0x17c, "3f"), ("dome RGB", 0x188, "3f"),
    ("default RGB", 0x194, "3f"), ("shadow intensity", 0x1a0, "d"), ("ambient RGB", 0x1a8, "3f"),
    ("ambient intensity", 0x1b4, "d"), ("haze RGB", 0x1bc, "3f"), ("haze amount", 0x1c8, "d"),
    ("fog RGB", 0x1d0, "3f"), ("fog thickness", 0x1dc, "d"), ("fog amount", 0x1e4, "d"),
    ("moon phase angle", 0x2a8, "d"), ("moon phase ES", 0x2b0, "d"), ("moon phase TA", 0x2b8, "d"),
    ("moon phase hardness", 0x2c0, "d"), ("maximum illumination scale", 0x2d0, "d"),
    ("LinkColBl", 0x2d8, "d"), ("LinkValBl", 0x2e0, "d"),
    ("primary ring width", 0x2f0, "d"), ("secondary ring width", 0x2f8, "d"),
    ("rainbow visibility", 0x308, "d"), ("primary rainbow width", 0x310, "d"),
    ("secondary rainbow width", 0x318, "d"), ("visible air density", 0x340, "d"),
    ("wind direction", 0x348, "d"), ("wind speed", 0x350, "d"), ("wind turbulence", 0x358, "d"),
)
SUN_FIELDS = (
    ("disc RGB", 0x344, "3f"), ("halo RGB", 0x350, "3f"), ("sun direction", 0x35c, "3d"),
)
MATERIAL_FIELDS = (
    ("diffuse RGB", 0x12c, "3f"), ("ambient RGB", 0x164, "3f"), ("specular RGB", 0x19c, "3f"),
    ("specular exponent channels", 0x1d4, "3f"), ("transparency RGB", 0x20c, "3f"),
    ("diffuse", 0x244, "f"), ("ambient", 0x26c, "f"), ("specular", 0x294, "f"),
    ("transparency", 0x2bc, "f"), ("reflection", 0x2e4, "f"), ("bump", 0x30c, "f"), ("metallic", 0x334, "f"),
    ("HT density", 0x35c, "f"), ("volume RGB", 0x368, "3f"), ("refraction", 0x374, "f"),
    ("HT edge", 0x378, "f"), ("HT sharpness", 0x37c, "f"), ("HT quality", 0x380, "f"),
)
PROPERTY_FIELDS = {
    "Obj_ePosition": (0xc0, "3d"), "Obj_eOrigin": (0xc0, "3d"), "Obj_eOrient": (0xc0, "4d"),
    "Obj_eScale": (0xc0, "3d"), "Obj_eShear": (0xc0, "3d"),
    "Cam_eCraOrient": (0xc0, "3d"), "Cam_eCorpOrient": (0xc0, "4d"), "SunL_eSunVctr": (0xc0, "3d"),
    "SunL_eDiscClr": (0xc0, "3f"), "SunL_eHaloClr": (0xc0, "3f"),
    "HF_eGradShift": (0xc0, "i"), "HF_eClipMin": (0xc0, "d"), "HF_eClipMax": (0xc0, "d"),
    "Mat_eSpecExp": (0xdc, "3f"), "Mat_eVolC": (0xc0, "3f"),
    **{f"Mat_e{name}": (0xc0, "f") for name in ("Refract", "HTEdge", "HTSharp", "HTQuality")},
    **{f"Mat_e{name}C": (0xdc, "3f") for name in ("Diffuse", "Ambient", "Specular", "Trans")},
    **{f"Mat_e{name}": (0xdc, "f") for name in
       ("Diffuse", "Ambient", "Specular", "Trans", "Reflect", "Bump", "Metallic", "HTDensity")},
    **{f"Cam_e{name}": (0xc0, "d") for name in ("Bank", "FOV", "PanX", "PanY", "ZoomX", "ZoomY")},
    **{f"Tor_e{name}Rad": (0xc0, "d") for name in ("Major", "Minor")},
}


def property_field(class_name: str) -> tuple[int, str] | None:
    if class_name.startswith("Sky_e"):
        return 0xc0, "3f" if class_name.endswith("C") else "d"
    return PROPERTY_FIELDS.get(class_name)


def tag(payload: bytes, offset: int, endian: str) -> bytes:
    code = payload[offset:offset + 4]
    return code[::-1] if endian == "<" else code