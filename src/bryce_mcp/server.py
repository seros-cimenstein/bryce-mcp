"""Bryce 3D 3.0 MCP server: a Y2K-look scene generator built on Bryce 3D alone.

Layers:
  * Asset tools (no Bryce needed): heightmaps for the Terrain Editor, textured OBJ meshes, rocks, tileable textures.
  * Scenes: scene_build writes .br3 files from JSON; y2k_generate composes seeded Y2K scenes for it.
  * Bryce tools: launch Bryce under Wine, screenshot it, click/type/press keys, run saved macros (import, render, ...).
"""

from __future__ import annotations

import functools
import io
import json
import os
import re
import time
from pathlib import Path
from typing import Literal

import numpy as np
from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from PIL import Image as PILImage

from . import gui, mesh, terrain, texture, y2k


class _Server(MCPServer):
    def tool(self, *args, **kwargs):  # type: ignore[override]
        """Register tools so expected failures reach the client as their message, not 'Error executing tool'.
        Returns the undecorated function, so tools can call each other directly."""
        register = super().tool(*args, **kwargs)

        def deco(fn):
            @functools.wraps(fn)
            def wrapper(*a, **kw):
                try:
                    return fn(*a, **kw)
                except (gui.GuiError, ValueError, FileNotFoundError) as e:
                    raise ToolError(str(e)) from e

            register(wrapper)
            return fn

        return deco


mcp = _Server(
    "bryce",
    instructions=(
        "For a Y2K look (chrome, glass bubbles, neon grids, gradient skies), start with y2k_generate, then tweak "
        "its saved spec with scene_build. Otherwise default to scene_build: it writes a native Bryce 3.0 .br3 "
        "scene from a JSON spec, opens it in Bryce and renders it, with no GUI clicking. Generate assets with the "
        "asset tools first (terrain_generate heightmaps, rock_generate/mesh_write OBJs) and reference them in the "
        "spec. Use the GUI-driving bryce_* "
        "tools (click, key, type, macros, import_object) only for something scene_build cannot express, and "
        "say so first. Bryce runs on a private X display, so clicks never touch the user's desktop; take "
        "bryce_screenshot before clicking: coordinates are pixels in that screenshot, relative to the window."
    ),
)


def asset_dir() -> Path:
    d = Path(os.environ.get("BRYCE_ASSETS") or gui.load_config().get("assets") or Path.home() / "BryceAssets").expanduser()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")
    if not s:
        raise ValueError("name must contain letters or digits")
    return s


def _png(arr: np.ndarray, max_side: int = 768) -> Image:
    img = PILImage.fromarray(arr)
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), PILImage.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return Image(data=buf.getvalue(), format="png")


def _paths(paths: list[Path]) -> str:
    return "\n".join(f"  {p}  ->  {gui.to_windows_path(p)}" for p in paths)


# =========================================================================== assets


@mcp.tool()
def terrain_generate(
    name: str,
    kind: Literal["rolling", "mountains", "canyon", "island", "dunes", "mesa"] = "mountains",
    size: int = 1024,
    seed: int = 1,
    scale: float = 3.0,
    roughness: float = 0.5,
    erosion: int = 0,
    palette: Literal["alpine", "desert", "temperate", "volcanic", "tropical"] = "alpine",
    bit_depth: Literal[8, 16] = 16,
    mesh_resolution: int = 256,
    mesh_width: float = 100.0,
    mesh_height: float = 0.0,
) -> list:
    """Generate a procedural landscape for Bryce.

    Writes into the asset folder:
      <name>_height.png  grayscale heightmap: Terrain Editor > Picture (or drag onto a terrain) to load it.
      <name>_color.png   matching colour texture (height bands + rock on steep slopes).
      <name>.obj/.mtl    textured mesh of the same terrain: File > Import Object.
    Returns a shaded preview so you can judge the shape before using it.

    scale: large features across the map (2 = one big massif, 8 = many hills). roughness 0..1.
    erosion: thermal-erosion passes (0 = default for the kind). bit_depth 16 avoids terracing on smooth slopes;
    use 8 if your Bryce version rejects 16-bit images. mesh_resolution: grid cells per side of the OBJ.
    mesh_height: peak height in Bryce units (0 = natural relief for the kind, e.g. low dunes, tall mountains).
    The preview shows the map from above (left) and the mesh in 3D (right).
    """
    size = int(np.clip(size, 64, 4096))
    slug = _slug(name)
    out = asset_dir()
    h = terrain.generate(kind, size, seed, scale, roughness, erosion)
    if mesh_height <= 0:
        mesh_height = terrain.RELIEF[kind] * mesh_width
    height_scale = mesh_height / mesh_width

    hp = out / f"{slug}_height.png"
    if bit_depth == 16:
        PILImage.fromarray((h * 65535).astype(np.uint16)).save(hp)
    else:
        PILImage.fromarray((h * 255).round().astype(np.uint8), "L").save(hp)
    cp = out / f"{slug}_color.png"
    rgb = terrain.colorize(h, palette, seed, height_scale)
    PILImage.fromarray(rgb).save(cp)

    step = max(1, size // max(16, mesh_resolution))
    verts, faces, uvs = mesh.heightmap_mesh(h, mesh_width, mesh_height, step)
    objs = mesh.write_obj(out / f"{slug}.obj", verts, faces, uvs, material=slug, texture=cp, color=(1, 1, 1))

    top = terrain.shaded_preview(h, rgb, height_scale)
    pstep = max(1, size // 128)
    pv_v, pv_f, _ = mesh.heightmap_mesh(h, mesh_width, mesh_height, pstep)
    face_rgb = mesh.block_mean(rgb.astype(np.float64), pstep).reshape(-1, 3) / 255
    persp = mesh.preview(pv_v, pv_f, 512, 35, 35, colors=face_rgb[pv_f[:, 0]])
    pv = np.concatenate([np.asarray(PILImage.fromarray(top).resize((512, 512), PILImage.LANCZOS)), persp], axis=1)
    text = (
        f"{kind} terrain '{slug}' ({size}x{size}, seed {seed}); mesh {len(verts)} verts / {len(faces)} tris, "
        f"{mesh_width:g} wide x {mesh_height:g} tall.\n"
        f"Files (Linux -> Windows path for Bryce):\n{_paths([hp, cp, *objs])}"
    )
    return [text, _png(pv)]


@mcp.tool()
def rock_generate(
    name: str,
    seed: int = 1,
    size: float = 2.0,
    facets: int = 14,
    roughness: float = 0.5,
    flatten: float = 0.6,
    detail: int = 5,
    texture_kind: Literal["rock", "lava", "marble", "sand"] = "rock",
) -> list:
    """Generate a boulder as a textured OBJ (File > Import Object in Bryce) and return a preview render.

    facets: number of cutting planes (fewer = blockier). flatten: vertical squash 0.2..1. detail: icosphere
    subdivisions 3..6 (5 = 10k triangles).
    """
    slug = _slug(name)
    out = asset_dir()
    verts, faces = mesh.rock(seed, size, int(np.clip(facets, 4, 64)), roughness, float(np.clip(flatten, 0.1, 1.5)), int(np.clip(detail, 2, 6)))
    # Spherical UV projection is good enough for a noise texture on a rock.
    c = verts - verts.mean(axis=0)
    u = 0.5 + np.arctan2(c[:, 2], c[:, 0]) / (2 * np.pi)
    v = 0.5 + np.arcsin(np.clip(c[:, 1] / np.linalg.norm(c, axis=1), -1, 1)) / np.pi
    tex = out / f"{slug}_tex.png"
    PILImage.fromarray(texture.generate(texture_kind, 1024, seed, 4)).save(tex)
    objs = mesh.write_obj(out / f"{slug}.obj", verts, faces, np.stack([u, v], 1), material=slug, texture=tex, color=(1, 1, 1))
    pv = mesh.preview(verts, faces)
    return [f"rock '{slug}': {len(verts)} verts / {len(faces)} tris, {size} units wide.\n{_paths([*objs, tex])}", _png(pv)]


@mcp.tool()
def texture_generate(
    name: str,
    kind: Literal["rock", "marble", "wood", "clouds", "sand", "grass", "lava"],
    size: int = 1024,
    seed: int = 1,
    scale: int = 4,
) -> list:
    """Generate a seamless (tileable) texture PNG for the Materials Lab picture editor. scale = features across."""
    slug = _slug(name)
    size = int(np.clip(size, 64, 4096))
    rgb = texture.generate(kind, size, seed, scale)
    p = asset_dir() / f"{slug}.png"
    PILImage.fromarray(rgb).save(p)
    return [f"{kind} texture '{slug}' {size}x{size}, tileable.\n{_paths([p])}", _png(rgb, 512)]


@mcp.tool()
def mesh_write(
    name: str,
    vertices: list[list[float]],
    faces: list[list[int]],
    color: list[float] = [0.7, 0.7, 0.7],  # noqa: B006
) -> list:
    """Write arbitrary geometry as OBJ for Bryce. vertices: [[x,y,z],...] (Y up). faces: 0-based vertex indices,
    triangles or convex polygons (fan-triangulated). color: diffuse RGB 0..1."""
    v = np.asarray(vertices, dtype=np.float64)
    if v.ndim != 2 or v.shape[1] != 3:
        raise ValueError("vertices must be a list of [x, y, z]")
    tris = []
    for f in faces:
        if len(f) < 3:
            raise ValueError(f"face {f} has fewer than 3 vertices")
        if max(f) >= len(v) or min(f) < 0:
            raise ValueError(f"face {f} references a vertex outside 0..{len(v) - 1}")
        tris += [(f[0], f[i], f[i + 1]) for i in range(1, len(f) - 1)]
    t = np.asarray(tris, dtype=np.int64)
    slug = _slug(name)
    objs = mesh.write_obj(asset_dir() / f"{slug}.obj", v, t, material=slug, color=tuple(color[:3]))
    return [f"mesh '{slug}': {len(v)} verts / {len(t)} tris.\n{_paths(objs)}", _png(mesh.preview(v, t))]


@mcp.tool()
def assets_list() -> str:
    """List generated assets with their Windows paths (what to type into Bryce's file dialogs)."""
    files = sorted(p for p in asset_dir().iterdir() if p.is_file())
    if not files:
        return f"{asset_dir()} is empty"
    return f"{asset_dir()}:\n" + "\n".join(f"  {p.name:40s} {p.stat().st_size // 1024:>7d} KB  {gui.to_windows_path(p)}" for p in files)


def _read_obj(path: Path) -> tuple[np.ndarray, np.ndarray]:
    verts, faces = [], []
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("v "):
            verts.append([float(t) for t in line.split()[1:4]])
        elif line.startswith("f "):
            idx = [int(t.split("/")[0]) for t in line.split()[1:]]
            idx = [i - 1 if i > 0 else len(verts) + i for i in idx]
            faces += [(idx[0], idx[i], idx[i + 1]) for i in range(1, len(idx) - 1)]
    return np.asarray(verts), np.asarray(faces, dtype=np.int64)


@mcp.tool()
def asset_preview(path: str, yaw: float = 35.0, pitch: float = 25.0) -> list:
    """Show an asset: images are returned as-is (downscaled), OBJ meshes are rendered flat-shaded.
    `path` may be a file name inside the asset folder or an absolute path."""
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = asset_dir() / p
    if not p.exists():
        raise FileNotFoundError(p)
    if p.suffix.lower() == ".obj":
        v, f = _read_obj(p)
        if len(f) > 400_000:
            raise ValueError(f"{len(f)} triangles is too many to preview")
        return [f"{p.name}: {len(v)} verts / {len(f)} tris", _png(mesh.preview(v, f, 640, yaw, pitch))]
    img = PILImage.open(p)
    if img.mode == "I;16":
        img = PILImage.fromarray((np.asarray(img) >> 8).astype(np.uint8))
    return [f"{p.name}: {img.size[0]}x{img.size[1]} {img.mode}", _png(np.asarray(img.convert("RGB")))]


# =========================================================================== Bryce GUI


def _shot(w: gui.Window) -> list:
    return [f"window {w.id} {w.title!r} {w.width}x{w.height} (click coordinates are pixels in this image)", Image(data=gui.screenshot(w), format="png")]


def _after(w: gui.Window | None = None) -> list:
    """Screenshot following an input: the whole screen if that was the target, else whatever Bryce window has focus."""
    if w is not None and w.id == 0:
        return _shot(gui.screen())
    try:
        return _shot(gui.resolve_window(None))
    except gui.GuiError:  # the input closed Bryce's last window
        return _shot(gui.screen())


@mcp.tool()
def bryce_status() -> str:
    """Where Bryce is installed, its display, whether it is running, its windows, the asset folder and saved macros."""
    exe = gui.find_exe()
    cfg = gui.load_config()
    try:
        wins = gui.windows()
    except gui.GuiError as e:
        wins, err = [], str(e)
    else:
        err = ""
    lines = [
        f"wine prefix: {gui.wineprefix()}",
        f"executable:  {exe or 'NOT FOUND (install with bryce_install, or set exe with bryce_configure)'}",
        f"display:     {os.environ.get('BRYCE_DISPLAY') or cfg.get('_display', 'not started')} "
        f"(mode {cfg.get('display_mode', 'xvfb')}, screen {cfg.get('screen', gui.DEFAULT_SCREEN)})",
        f"running:     {'yes' if wins else 'no'}{' (' + err + ')' if err else ''}",
        *[f"  window {w.id}: {w.title!r} {w.width}x{w.height} at ({w.x},{w.y})" for w in wins],
        f"assets:      {asset_dir()}  ({gui.to_windows_path(asset_dir())})",
        f"macros:      {', '.join(sorted(gui.macros()))}",
        f"import_object macro: {'recorded' if 'import_object' in gui.macros() else 'not recorded yet'}",
        f"config:      {gui.CONFIG_PATH}",
    ]
    return "\n".join(lines)


@mcp.tool()
def bryce_configure(
    display_mode: Literal["xvfb", "xwayland", ""] = "",
    screen: str = "",
    exe: str = "",
    wineprefix: str = "",
    assets: str = "",
) -> str:
    """Change settings (empty = keep). display_mode: 'xvfb' headless (default) or 'xwayland' (a visible window the
    user can watch and use; on tiling compositors float it so it keeps its size). screen: e.g. '1600x1000'.
    exe: path to Bryce's .exe if auto-detection fails. Display changes apply after bryce_quit(stop_display=True)."""
    if screen and not re.fullmatch(r"\d{3,5}x\d{3,5}", screen):
        raise ValueError("screen must look like 1600x1000")
    for label, p in (("exe", exe), ("wineprefix", wineprefix)):
        if p and not Path(p).expanduser().exists():
            raise ValueError(f"{label} {p} does not exist")
    gui.update_config(display_mode=display_mode or None, screen=screen or None, exe=exe or None,
                      wineprefix=wineprefix or None, assets=assets or None)
    return bryce_status()


@mcp.tool()
def bryce_install(installer_path: str) -> list:
    """Run the Bryce 3D 3.0 installer (.exe or .msi) under Wine on the private display, then return a screenshot of the
    whole screen. Drive the wizard with bryce_click/bryce_key/bryce_type using window='screen'.
    When it finishes, call bryce_status to confirm the executable is found."""
    pid = gui.run_installer(Path(installer_path))
    time.sleep(8)  # installers take a while to draw their first page
    return [f"installer started (pid {pid}) in prefix {gui.wineprefix()}; log: {gui.LOG_PATH}", *_shot(gui.screen())]


@mcp.tool()
def bryce_launch() -> list:
    """Start Bryce under Wine (no-op if already running) and return a screenshot of its main window."""
    return _shot(gui.launch())


@mcp.tool()
def bryce_quit(force: bool = False, stop_display: bool = False) -> str:
    """Close Bryce with Alt+F4 (it may ask to save), or force=True to kill every process in the Wine prefix.
    stop_display=True also shuts the private X display down (needed after changing display settings)."""
    msg = gui.quit_bryce(force)
    if stop_display:
        msg += "; " + gui.stop_display()
    return msg


@mcp.tool()
def bryce_windows() -> str:
    """List Bryce's visible windows (main window and dialogs) with ids and geometry."""
    wins = gui.windows()
    return "\n".join(f"{w.id}: {w.title!r} {w.width}x{w.height} at ({w.x},{w.y})" for w in wins) or "no Bryce windows"


@mcp.tool()
def bryce_screenshot(window: str = "") -> list:
    """Screenshot a Bryce window, including any menu or dialog open on top of it. window: '' = the focused Bryce
    window or the main one; 'screen' = the whole private display; a number = X window id;
    text = regex on the window title (e.g. 'open', 'material')."""
    return _shot(gui.resolve_window(window or None))


@mcp.tool()
def bryce_click(x: int, y: int, window: str = "", button: Literal["left", "right"] = "left", double: bool = False) -> list:
    """Click at (x, y) pixels relative to the window's top-left (as in bryce_screenshot of the same window).
    Returns a new screenshot."""
    w = gui.resolve_window(window or None)
    gui.click(w, x, y, button=3 if button == "right" else 1, repeat=2 if double else 1)
    return _after(w)


@mcp.tool()
def bryce_key(keys: str, window: str = "") -> list:
    """Press key combos, xdotool syntax, space-separated for a sequence: 'ctrl+r', 'Return', 'alt+F4', 'Escape Tab'.
    Returns a screenshot afterwards."""
    w = gui.resolve_window(window or None)
    gui.key(w, keys)
    return _after(w)


@mcp.tool()
def bryce_type(text: str, window: str = "", press_enter: bool = False) -> list:
    """Type literal text into the focused field (e.g. a file dialog). Returns a screenshot."""
    w = gui.resolve_window(window or None)
    gui.type_text(w, text)
    if press_enter:
        gui.key(w, "Return")
    return _after(w)


@mcp.tool()
def bryce_macro_list() -> str:
    """Show every macro (built-in and recorded) with its steps."""
    return "\n".join(f"{n}: {json.dumps(s)}" for n, s in sorted(gui.macros().items()))


@mcp.tool()
def bryce_macro_save(name: str, steps: list[dict]) -> str:
    """Save a reusable step list (overrides a built-in of the same name). Step forms:
      {"click": [x, y]}  {"double_click": [x, y]}  {"right_click": [x, y]}   window-relative pixels
      {"move": [x, y]}   move the pointer without clicking
      {"key": "ctrl+r"}  {"type": "{path}"}   ({path} is filled from bryce_macro_run params)
      {"wait": 1.5}      {"wait_window": "open|import", "timeout": 15}
    Use {"wait_window": "open|^$", "new": True} to include untitled Bryce 3D 3.0 dialogs while ignoring existing palettes.
    Optional per step: "window": title regex to target, "pause": seconds after the step (default 0.2).
    Menu macros should start with {"key": "Escape Escape"}: one Escape leaves a Windows menu bar armed, and the
    next click on it then closes instead of opening.
    Example import_object: [{"key":"Escape Escape"}, {"click":[30,12]}, {"click":[60,180]},
                            {"wait_window":"open|import"}, {"type":"{path}"}, {"key":"Return"}]"""
    gui.save_macro(name, steps)
    return f"saved macro {name!r} ({len(steps)} steps) to {gui.CONFIG_PATH}"


@mcp.tool()
def bryce_macro_delete(name: str) -> str:
    """Delete a recorded macro (built-ins come back if a recorded one shadowed them)."""
    return f"deleted {name!r}" if gui.delete_macro(name) else f"no recorded macro {name!r}"


@mcp.tool()
def bryce_macro_run(name: str, path: str = "", screenshot: bool = True) -> list:
    """Run a macro. `path` (Linux path or asset file name) is converted to a Windows path and fills {path}."""
    params = {}
    if path:
        p = Path(path).expanduser()
        if not p.is_absolute():
            p = asset_dir() / p
        params["path"] = gui.to_windows_path(p)
    log = gui.run_macro(name, params)
    out: list = [f"ran {name!r}:\n  " + "\n  ".join(log)]
    if screenshot:
        out += _after()
    return out


@mcp.tool()
def bryce_import_object(path: str) -> list:
    """Import an OBJ (or 3DS/DXF/...) into the open Bryce scene via the recorded 'import_object' macro.

    If the macro is missing, the error explains how to record it once."""
    if "import_object" not in gui.macros():
        raise gui.GuiError(
            "macro 'import_object' is not recorded yet. Record it once: bryce_screenshot, bryce_click the File menu, "
            "find 'Import Object...' in the returned screenshot, then bryce_macro_save('import_object', "
            '[{"key": "Escape Escape"}, {"click": [fileX, fileY]}, {"click": [itemX, itemY]}, '
            '{"wait_window": "open|import"}, {"type": "{path}"}, {"key": "Return"}]) and call bryce_import_object again.'
        )
    return bryce_macro_run("import_object", path)


@mcp.tool()
def bryce_open_scene(path: str) -> list:
    """Open a .br3 scene by restarting Bryce with the file on its command line. Unsaved work in the
    running Bryce is lost; save it first (bryce_macro_run 'save_scene'). More reliable than the File > Open dialog."""
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = asset_dir() / p
    if not p.is_file():
        raise FileNotFoundError(f"{p} is not a scene file")
    w = gui.launch(scene=p)
    if not _wait_stable(w, quiet=3.0, timeout=60.0):
        raise gui.GuiError(f"Bryce did not settle within 60s after opening {p}")
    return _shot(w)


@mcp.tool()
def bryce_render(clear: bool = False) -> list:
    """Start rendering the current scene (Ctrl+R; clear=True uses Ctrl+Alt+R). Rendering continues in Bryce:
    take bryce_screenshot later to watch progress."""
    return bryce_macro_run("clear_and_render" if clear else "render")


# =========================================================================== code in, scene out

# Bryce 3.0 draws a fixed 640x480 interface inside a main window that can be much larger (it fills the display).
# The 3D view / render area sits here, relative to the interface's top-left corner.
_VIEW_BOX = (140, 80, 620, 440)  # 480x360, the render size


def _view_box(w: gui.Window) -> tuple[int, int, int, int]:
    """_VIEW_BOX in `w`'s pixels. The interface origin is the top-left of the 140-pixel-wide control palette on the
    left; if that palette is not found, assume the interface is centred."""
    palette = next((o for o in gui.windows() if o.width == 140 and o.height > 400), None)
    ox, oy = (palette.x - w.x, palette.y - w.y) if palette else ((w.width - 640) // 2, (w.height - 480) // 2)
    l, t, r, b = _VIEW_BOX
    return (ox + l, oy + t, ox + r, oy + b)


def _view_image(w: gui.Window) -> PILImage.Image:
    return PILImage.open(io.BytesIO(gui.screenshot(w))).convert("RGB").crop(_view_box(w))


def _view_pixels(w: gui.Window) -> bytes:
    return _view_image(w).convert("L").resize((97, 72)).tobytes()


def _wait_stable(w: gui.Window, quiet: float, timeout: float) -> bool:
    """Poll the view until it stops changing for `quiet` seconds. False if `timeout` ran out first."""
    deadline = time.monotonic() + timeout
    last, since = _view_pixels(w), time.monotonic()
    while time.monotonic() < deadline:
        time.sleep(1.0)
        cur = _view_pixels(w)
        if cur != last:
            last, since = cur, time.monotonic()
        elif time.monotonic() - since >= quiet:
            return True
    return False


@mcp.tool()
def scene_build(spec: dict, name: str = "scene", render: bool = True, render_timeout: float = 180.0) -> list:
    """Code in, scene out: write a Bryce 3.0 .br3 scene from a JSON spec, open it in Bryce and render it.
    No GUI clicking. The file lands in the asset folder as <name>.br3; it opens in Bryce 3.0 (File > Open) as-is.

    spec (all units are Bryce UI units, as in the Object Attributes dialog; Y is up):
      sky:    {base_rgb, horizon_rgb: [r,g,b] 0..1, haze, cloud_cover: 0..100,
               fog: {amount, thickness, rgb}, sun: {direction: [x,y,z]} or {azimuth_deg, elevation_deg}}
      camera: {position: [x,y,z], look_at: [x,y,z] or rotation_deg: [x,y,z], fov_deg}
      objects: [{type: terrain|sphere|cube|cylinder|cone|pyramid|torus|water|clouds|ground|rock|square|mesh,
                 name, position, size, rotation_deg: [x,y,z], color: [r,g,b] 0..1,
                 heightmap: PNG path or heights: 2D list (terrain), obj: OBJ path (mesh)}]
    Heightmaps from terrain_generate (<name>_height.png) and OBJ files from rock_generate/mesh_write fit directly;
    relative paths resolve against the asset folder.
    render=True restarts Bryce (only Bryce) with the scene, renders it, saves the picture next to the scene as
    <name>_render.png and returns it."""
    from .br3.build import build_scene

    out = asset_dir() / f"{_slug(name)}.br3"
    build_scene(spec, out, asset_base=asset_dir())
    try:
        where = f"; Windows path {gui.to_windows_path(out)}"
    except gui.GuiError:
        where = ""
    lines = [f"wrote {out} ({out.stat().st_size} bytes){where}"]
    if not render:
        return lines
    w = gui.launch(scene=out)
    if not _wait_stable(w, quiet=3.0, timeout=60.0):  # scene load + view draw
        raise gui.GuiError("Bryce did not settle within 60s after opening the scene; check bryce_screenshot")
    before = _view_pixels(w)
    gui.key(w, "ctrl+r")
    deadline = time.monotonic() + 20.0
    while _view_pixels(w) == before:  # a render always repaints the view
        if time.monotonic() > deadline:
            raise gui.GuiError("Ctrl+R did not start a render within 20s; check bryce_screenshot")
        time.sleep(0.5)
    done = _wait_stable(w, quiet=6.0, timeout=render_timeout)
    lines.append("render finished (image stopped changing)" if done
                 else f"render still changing after {render_timeout}s; take bryce_screenshot later")
    img = _view_image(w)
    shot = out.with_name(f"{out.stem}_render.png")
    img.save(shot)
    lines.append(f"render saved to {shot}")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return [*lines, Image(data=buf.getvalue(), format="png")]


@mcp.tool()
def y2k_generate(theme: Literal["chrome", "sunset", "bubble", "cyber"] = "chrome", seed: int = 1, name: str = "",
                 render: bool = True, render_timeout: float = 180.0) -> list:
    """Generate a Y2K-look Bryce 3.0 scene and render it (through scene_build).

    Themes:
      chrome  mirror orbs or a chrome ring on a checkerboard under a gradient sky
      sunset  chrome ring around a neon orb over a purple sea, glossy pyramids, low sun and coloured haze
      bubble  glass bubbles over a lagoon with green hills and a bright cloudy sky
      cyber   chrome shape inside a tilted ring above a neon grid floor in a dark fogged void
    seed varies palette, layout and object counts; the same theme and seed give the same scene.
    Writes <name>.json (the spec, to tweak and rebuild with scene_build), <name>.br3 and <name>_render.png in the
    asset folder. name defaults to y2k_<theme>_<seed>."""
    spec = y2k.spec(theme, seed)
    name = name or f"y2k_{theme}_{seed}"
    spec_path = asset_dir() / f"{_slug(name)}.json"
    spec_path.write_text(json.dumps(spec))
    return [f"spec saved to {spec_path}", *scene_build(spec, name, render, render_timeout)]


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
