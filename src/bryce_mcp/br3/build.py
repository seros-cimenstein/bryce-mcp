"""Build a Bryce 3.0 scene from a JSON spec and Bryce-saved prototypes.

Camera ``fov_deg`` is horizontal on the template's 4:3 canvas. Objects can
override ``transparency`` (0 opaque), ``reflection``, and ``specular`` as
constant material channels in [0, 1]. Textured prototypes with any material
override, and colored planes, use a cloned plain material.
"""

import argparse
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
import json
from math import atan, cos, degrees, isfinite, radians, sin, tan
from pathlib import Path
import sys

import numpy as np
from PIL import Image

from .scene import SceneEditor

_PROTOTYPES = {
    "terrain": "Terrain 1", "sphere": "Sphere 1", "cube": "Cube 1", "cylinder": "Cylinder 1",
    "cone": "Cone 1", "pyramid": "Pyramid 1", "torus": "Torus 1", "water": "Plane 2",
    "clouds": "Plane 3", "ground": "Plane 1", "rock": "Stone 1", "square": "2D Face 1",
    "mesh": "Stone 1",
}
_RESOLUTIONS = (128, 256, 512)
_OPTICS_FIELDS = ("transparency", "reflection", "specular")
_WATER_COLOR = (0.06, 0.22, 0.30)
_WATER_OPTICS = {"transparency": 0.0, "reflection": 0.4, "specular": 0.25}


@dataclass(slots=True)
class _Object:
    kind: str
    name: str
    transform: dict
    color: tuple[float, float, float] | None
    optics: dict[str, float]
    heightmap: Path | None
    heights: np.ndarray | None
    resolution: int | None
    obj: Path | None


def _mapping(value, label: str, allowed: set[str]) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    unknown = value.keys() - allowed
    if unknown:
        raise ValueError(f"{label}: unknown field(s) {', '.join(map(str, sorted(unknown, key=str)))}")
    return value


def _number(value, label: str) -> float:
    if type(value) not in (int, float):
        raise ValueError(f"{label} must be a finite number")
    try:
        number = float(value)
    except OverflowError:
        raise ValueError(f"{label} must be a finite number") from None
    if not isfinite(number):
        raise ValueError(f"{label} must be a finite number")
    return number


def _vec(value, label: str) -> tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{label} must be a three-element vector")
    x, y, z = (_number(v, f"{label}[{i}]") for i, v in enumerate(value))
    return x, y, z


def _rgb(value, label: str) -> tuple[float, float, float]:
    vals = _vec(value, label)
    if not all(0 <= v <= 1 for v in vals):
        raise ValueError(f"{label} RGB components must be in [0, 1]")
    return vals


def _path(value, label: str, base: Path) -> Path:
    if not isinstance(value, str) or not value or "\0" in value:
        raise ValueError(f"{label} must be a nonempty path string")
    try:
        return base / Path(value).expanduser()
    except RuntimeError as exc:  # "~user/..." with an unknown user
        raise ValueError(f"{label}: {exc}") from None


def _name(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"{label} must be a nonempty Bryce object name")
    try:
        size = len(value.encode("latin-1"))
    except UnicodeEncodeError:
        raise ValueError(f"{label} must fit the Bryce single-byte name field") from None
    if size > 31:
        raise ValueError(f"{label} must be at most 31 bytes")
    return value


def _inline_heights(value, label: str) -> np.ndarray:
    try:
        grid = np.asarray(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a rectangular grid of uint16 heights") from None
    if (grid.ndim != 2 or not grid.size or grid.dtype.kind not in "iu"
            or grid.min() < 0 or grid.max() > 65535):
        raise ValueError(f"{label} must be a rectangular grid of integers in [0, 65535]")
    return grid.astype(np.uint16, copy=False)


def _objects(value, base: Path) -> list[_Object]:
    if not isinstance(value, list):
        raise ValueError("objects must be an array")
    out = []
    counts = Counter()
    names = set()
    for i, record in enumerate(value):
        label = f"objects[{i}]"
        if not isinstance(record, dict):
            raise ValueError(f"{label} must be an object")
        kind = record.get("type")
        if not isinstance(kind, str) or kind not in _PROTOTYPES:
            raise ValueError(f"{label}.type: unknown object type {kind!r}; choose from {', '.join(_PROTOTYPES)}")
        allowed = {"type", "name", "position", "size", "rotation_deg", "color", *_OPTICS_FIELDS}
        if kind == "terrain":
            allowed.update(("heightmap", "heights", "resolution"))
        if kind == "mesh":
            allowed.add("obj")
        _mapping(record, label, allowed)
        counts[kind] += 1
        name = _name(record.get("name", f"{kind.capitalize()} {counts[kind]}"), f"{label}.name")
        if name.casefold() in names:
            raise ValueError(f"{label}.name duplicates another object: {name!r}")
        names.add(name.casefold())
        transform = {key: _vec(record[key], f"{label}.{key}")
                     for key in ("position", "size", "rotation_deg") if key in record}
        if any(v < 0 for v in transform.get("size", ())):
            raise ValueError(f"{label}.size must be nonnegative")
        color = _rgb(record["color"], f"{label}.color") if "color" in record else None
        optics = {}
        for key in _OPTICS_FIELDS:
            if key in record:
                amount = _number(record[key], f"{label}.{key}")
                if not 0 <= amount <= 1:
                    raise ValueError(f"{label}.{key} must be in [0, 1]")
                optics[key] = amount
        resolution = record.get("resolution")
        if "resolution" in record and (type(resolution) is not int or resolution not in _RESOLUTIONS):
            raise ValueError(f"{label}.resolution must be 128, 256, or 512")
        if "heightmap" in record and "heights" in record:
            raise ValueError(f"{label}.heightmap and {label}.heights are mutually exclusive")
        if resolution is not None and "heightmap" not in record and "heights" not in record:
            raise ValueError(f"{label}.resolution requires a heightmap or heights")
        heightmap = _path(record["heightmap"], f"{label}.heightmap", base) if "heightmap" in record else None
        heights = _inline_heights(record["heights"], f"{label}.heights") if "heights" in record else None
        if kind == "mesh" and "obj" not in record:
            raise ValueError(f"{label}.obj is required for a mesh")
        obj = _path(record["obj"], f"{label}.obj", base) if "obj" in record else None
        out.append(_Object(kind, name, transform, color, optics, heightmap, heights, resolution, obj))
    return out


def _sky(value) -> tuple[dict, tuple[float, float, float] | None]:
    sky = _mapping(value, "sky", {"base_rgb", "horizon_rgb", "haze", "fog", "cloud_cover", "sun"})
    params = {key: _rgb(sky[key], f"sky.{key}") for key in ("base_rgb", "horizon_rgb") if key in sky}
    if "haze" in sky:
        params["haze_amount"] = _number(sky["haze"], "sky.haze")
        if params["haze_amount"] < 0:
            raise ValueError("sky.haze must be nonnegative")
    if "fog" in sky:
        fog = _mapping(sky["fog"], "sky.fog", {"amount", "thickness", "rgb"})
        for key in ("amount", "thickness"):
            if key in fog:
                number = _number(fog[key], f"sky.fog.{key}")
                if number < 0:
                    raise ValueError(f"sky.fog.{key} must be nonnegative")
                params[f"fog_{key}"] = number
        if "rgb" in fog:
            params["fog_rgb"] = _rgb(fog["rgb"], "sky.fog.rgb")
    if "cloud_cover" in sky:
        cover = _number(sky["cloud_cover"], "sky.cloud_cover")
        if not 0 <= cover <= 100:
            raise ValueError("sky.cloud_cover must be in [0, 100] Bryce UI units")
        params["cloud_cover"] = cover / 40
    direction = None
    if "sun" in sky:
        sun = _mapping(sky["sun"], "sky.sun", {"direction", "azimuth_deg", "elevation_deg"})
        if sun.keys() == {"direction"}:
            direction = _vec(sun["direction"], "sky.sun.direction")
            length_scale = max(map(abs, direction))
            if not length_scale:
                raise ValueError("sky.sun.direction cannot be zero")
            direction = tuple(x / length_scale for x in direction)
        elif sun.keys() == {"azimuth_deg", "elevation_deg"}:
            az = radians(_number(sun["azimuth_deg"], "sky.sun.azimuth_deg") % 360)
            elevation = _number(sun["elevation_deg"], "sky.sun.elevation_deg")
            if not -90 <= elevation <= 90:
                raise ValueError("sky.sun.elevation_deg must be in [-90, 90]")
            el = radians(elevation)
            direction = cos(el) * sin(az), sin(el), cos(el) * cos(az)
        else:
            raise ValueError("sky.sun needs either direction or both azimuth_deg and elevation_deg")
    return params, direction


def _camera(value) -> dict:
    keys = {"position", "look_at", "rotation_deg", "fov_deg"}
    camera = _mapping(value, "camera", keys)
    if "look_at" in camera and "rotation_deg" in camera:
        raise ValueError("camera.look_at and camera.rotation_deg are mutually exclusive")
    result = {key: _vec(camera[key], f"camera.{key}")
              for key in ("position", "look_at", "rotation_deg") if key in camera}
    if "fov_deg" in camera:
        fov = _number(camera["fov_deg"], "camera.fov_deg")
        if not 0 < fov < 180:
            raise ValueError("camera.fov_deg must be between 0 and 180")
        # The prototype's render measures f ≈ 316/tan(native/2), with
        # a 240 px horizontal half-width. Match f = 240/tan(horizontal/2).
        result["fov_deg"] = degrees(2 * atan((316 / 240) * tan(radians(fov) / 2)))
    return result


def _resample(grid: np.ndarray, resolution: int) -> np.ndarray:
    if grid.shape == (resolution, resolution):
        return grid
    # Pillow's F mode permits interpolation without narrowing uint16 to 8 bits.
    image = Image.fromarray(grid.astype(np.float32))
    image = image.resize((resolution, resolution), Image.Resampling.BILINEAR)
    return np.rint(np.asarray(image)).astype(np.uint16)


def _read_heightmap(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        if image.format != "PNG" or image.mode not in ("L", "I", "I;16", "I;16L", "I;16B"):
            raise ValueError(f"{path}: expected an 8- or 16-bit grayscale PNG")
        values = np.asarray(image, dtype=np.uint16)
        return values * 257 if image.mode == "L" else values


def _apply_object(scene: SceneEditor, obj: _Object, prototype: str, plain_material: str) -> None:
    color, optics = obj.color, obj.optics
    styled = color is not None or bool(optics)
    styled_water = styled and obj.kind == "water"
    use_plain = (styled_water or (color is not None and obj.kind in ("ground", "clouds", "square"))
                 or (styled and scene.has_textured_material(prototype)))
    scene.clone_object(prototype, obj.name, material_from=plain_material if use_plain else None)
    if styled_water:
        if color is None:
            color = _WATER_COLOR
        optics = _WATER_OPTICS | optics
    if obj.heightmap is not None:
        scene.set_heightfield(obj.name, _resample(_read_heightmap(obj.heightmap), obj.resolution or 256))
    elif obj.heights is not None:
        width, height = obj.heights.shape
        default = width if width == height and width in _RESOLUTIONS else 256
        scene.set_heightfield(obj.name, _resample(obj.heights, obj.resolution or default))
    if obj.obj is not None:
        scene.set_mesh(obj.name, obj.obj)
    if obj.transform:
        scene.set_object_transform(obj.name, **obj.transform)
    if color is not None:
        scene.set_material_diffuse(obj.name, color)
    if optics:
        scene.set_material_optics(obj.name, **optics)


def _build_scene(spec: dict, out_path: str | Path, asset_base: Path) -> Path:
    spec = _mapping(spec, "spec", {"sky", "camera", "objects"})
    objects = _objects(spec.get("objects", []), asset_base)
    sky, sun = _sky(spec.get("sky", {}))
    camera = _camera(spec.get("camera", {}))
    scene = SceneEditor()
    if sky:
        scene.set_sky(**sky)
    if sun is not None:
        scene.set_sun_direction(sun)
    if camera:
        # The prototype document renders from Director. Keep Perspective in sync
        # without changing opaque document/view flags.
        for name in ("director", "perspective"):
            scene.set_camera(name, scene_position=True, **camera)

    # Temporarily rename only prototypes that collide with requested names.
    # Originals are removed after cloning, including the default ground.
    wanted_names = {obj.name.casefold() for obj in objects}
    originals = dict.fromkeys(_PROTOTYPES.values())
    reserved = wanted_names | {name.casefold() for name in originals}
    serial = 1
    for name in originals:
        source = name
        if name.casefold() in wanted_names:
            while (candidate := f"_br3_prototype_{serial}").casefold() in reserved:
                serial += 1
            scene.rename_object(name, candidate)
            source = candidate
            reserved.add(candidate.casefold())
        originals[name] = source
    plain_material = originals[_PROTOTYPES["sphere"]]
    for i, obj in enumerate(objects):
        try:
            _apply_object(scene, obj, originals[_PROTOTYPES[obj.kind]], plain_material)
        except (OSError, ValueError) as exc:
            raise ValueError(f"objects[{i}] {obj.name!r}: {exc}") from exc
    for source in originals.values():
        scene.delete_object(source)

    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    scene.write(path)
    return path


def build_scene(spec: dict, out_path: str | Path, asset_base: str | Path | None = None) -> Path:
    """Build a scene with horizontal FOV. Relative asset paths resolve against `asset_base`
    (default: the working directory)."""
    return _build_scene(spec, out_path, Path(asset_base) if asset_base is not None else Path.cwd())


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path, help="JSON scene specification")
    parser.add_argument("output", type=Path, help="destination .br3 scene")
    args = parser.parse_args(argv)
    try:
        spec_path = args.spec.expanduser()
        with spec_path.open(encoding="utf-8") as file:
            spec = json.load(file)
        result = _build_scene(spec, args.output.expanduser(), spec_path.parent)
    except (OSError, ValueError) as exc:
        print(f"{args.spec}: {exc}", file=sys.stderr)
        return 1
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
