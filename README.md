<div align="center">

<img src="docs/logo.svg" width="84" alt="bryce-mcp ring logo">

# bryce-mcp

**Build editable Bryce 3D 3.0 scenes from JSON and render them with Bryce.**

This MCP server runs MetaCreations Bryce 3D 3.0 under Wine on Linux. Give it a scene spec or pick
a Y2K theme for chrome orbs, glass bubbles, neon grids and gradient skies from Bryce’s own late-90s renderer.

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab?logo=python&logoColor=white) ![MCP](https://img.shields.io/badge/protocol-MCP-525b72) ![Bryce on Wine](https://img.shields.io/badge/Bryce%203.0-Wine-722f37) ![License](https://img.shields.io/badge/license-MIT-7c9cff)

<img src="docs/y2k-themes.png" width="820" alt="Four Bryce renders: chrome checkerboard, neon sunset, glass bubbles over a lagoon and a ring above a neon grid">
<br>
<sub>Example scene renders from Bryce 3.0. Clockwise from top left: Chrome, Sunset, Cyber, Bubble.</sub>

</div>

---

## Why

Bryce has no scripting API and its native `.br3` format was undocumented. The server writes that
format directly so you can rebuild a scene without replaying menu clicks. It supports **Bryce 3D 3.0 only**,
not Bryce 4, 5, 6 or 7.

## What you get

| Layer | Needs Bryce? | What it does |
|---|---|---|
| **Assets** | no | Procedural terrains (heightmap PNG + colour texture + textured OBJ), boulders, tileable textures, arbitrary OBJ geometry, previews the model can see |
| **GUI** | yes | Runs Bryce under Wine on a private X display, takes screenshots, clicks, types, presses keys, and replays recorded macros (import object, open scene, render) |
| **Scenes** | to render | `y2k_generate` composes seeded Y2K scenes; `scene_build` turns JSON into a native `.br3` file; both can render in Bryce |

## How it works

```mermaid
flowchart LR
  you(("You<br/>theme or spec<br/>choose a scene"))
  mcp(("MCP server<br/>theme or JSON<br/>takes the request"))
  you -->|"scene request"| mcp
  mcp -.->|"editable BR3"| you
  build(("Scene builder<br/>assets and prototypes<br/>writes BR3"))
  mcp -->|"JSON spec"| build
  bryce(("Bryce 3.0<br/>Wine display<br/>renders the scene"))
  build -->|"native scene file"| bryce
  bryce -.->|"rendered PNG"| mcp
```

## Quick start

You need Linux, Python 3.11 or newer and [uv](https://docs.astral.sh/uv/). Assets and offline
`.br3` builds don't need Bryce. To render, install Bryce 3D 3.0 and the system tools listed below.

```sh
cd ~/bryce-mcp
uv sync
```

System tools: `wine`, `xdotool`, `Xvfb` (or `Xwayland`), ImageMagick (`import`).

### Register with omp

`~/.omp/agent/mcp.json`:

```json
{
  "mcpServers": {
    "bryce": {
      "type": "stdio",
      "command": "uv",
      "args": ["run", "--project", "/path/to/bryce-mcp", "bryce-mcp"]
    }
  }
}
```

Claude Code: `claude mcp add bryce -- uv run --project ~/bryce-mcp bryce-mcp`

### Install Bryce

Run the Bryce 3D 3.0 installer from a Wine CD-ROM drive, or ask the agent to run `bryce_install` with its path; the
installer runs on the private display and the agent clicks through it with `window="screen"` screenshots. `bryce_status`
confirms the executable is found (auto-detected as `Bryce 3D.exe` under `drive_c/Bryce 3D` or `drive_c/Program Files*`;
override with `bryce_configure(exe=...)`).

Once Bryce is installed, ask your MCP client to call `y2k_generate(theme="chrome", seed=1)`, or pass
the JSON from an [example spec](examples/) to `scene_build`. Save any open work first: rendering restarts Bryce.

## Tool reference

**Assets** (written to `~/BryceAssets`, override with `BRYCE_ASSETS` or `bryce_configure(assets=...)`):

| Tool | Output |
|---|---|
| `terrain_generate` | `rolling`, `mountains`, `canyon`, `island`, `dunes`, `mesa`; palettes `alpine`, `desert`, `temperate`, `volcanic`, `tropical`. Writes `<name>_height.png` (16-bit by default, for the Terrain Editor), `<name>_color.png`, `<name>.obj/.mtl`. Returns a top-down + 3D preview. |
| `rock_generate` | Faceted boulder OBJ with a rock texture |
| `texture_generate` | Seamless `rock`, `marble`, `wood`, `clouds`, `sand`, `grass`, `lava` |
| `mesh_write` | Arbitrary vertices/faces as OBJ |
| `assets_list`, `asset_preview` | List files with their Windows paths; view an image or render an OBJ |

**GUI:**

| Tool | Does |
|---|---|
| `bryce_status`, `bryce_configure` | Install/display/macro state; settings |
| `bryce_install`, `bryce_launch`, `bryce_quit` | Lifecycle (`bryce_quit(stop_display=True)` also stops the X server) |
| `bryce_screenshot`, `bryce_windows` | See the window, including open menus and dialogs |
| `bryce_click`, `bryce_key`, `bryce_type` | Input; coordinates are pixels in the screenshot of that window |
| `bryce_macro_save/run/list/delete` | Record and replay step lists |
| `bryce_open_scene` | Restart Bryce with a scene file on its command line (unsaved work is lost) |
| `bryce_import_object`, `bryce_render` | Macro shortcuts |

<details>
<summary>Recording File menu macros</summary>

Built-in macros use Bryce 3.0's shortcuts: Ctrl+R render, Ctrl+Alt+R clear and render, Ctrl+O open, Ctrl+S save,
Ctrl+N new. **File > Save As and File > Import Object have no shortcut**, so the agent records them once from screenshots:

```json
[{"key": "Escape Escape"}, {"click": [fileX, fileY]}, {"click": [itemX, itemY]},
 {"wait_window": "open|import"}, {"type": "{path}"}, {"key": "Return"}]
```

The leading double Escape matters: a single Escape leaves a Windows menu bar armed, and the next click on it closes the menu
instead of opening it.

Bryce 3.0 hides its menu until the pointer reaches the top edge. Record a `{"move":[100,0],"pause":0.6}` step
before clicking File. Its Open and Import Object dialogs are untitled, so use `{"wait_window":"open|^$","new":true}`.
For a `save_scene_as` macro, select the existing filename with `{"key":"Home shift+End"}` before typing the new path.

</details>

## Y2K generator (`y2k_generate`)

`y2k_generate(theme, seed)` builds a complete scene, renders it and returns the picture. The seed changes palette,
layout and object counts; the same theme and seed always give the same scene. It writes `<name>.json` (the spec),
`<name>.br3` and `<name>_render.png` to `~/BryceAssets`; edit the JSON and pass it to `scene_build` to adjust a scene.

| Theme | Scene |
|---|---|
| `chrome` | Mirror orbs or a chrome ring on a checkerboard under a gradient sky |
| `sunset` | Chrome ring around a neon orb over a purple sea, glossy pyramids, low sun and coloured haze |
| `bubble` | Glass bubbles over a lagoon with rounded green hills and a bright cloudy sky |
| `cyber` | Chrome shape inside a tilted ring above a neon grid floor in a dark fogged void |

The four example renders at the top show these themes.

Material notes for Bryce 3.0: chrome is a dark colour with full reflection. Transparency adds the object's colour on
top of what shows through, so glass needs a dark tint; a bright colour turns it milky white.

## Code in, scene out (`scene_build`)

`scene_build(spec, name)` writes a Bryce 3.0 `.br3` file straight from a JSON spec, with no GUI clicking. It then
restarts Bryce with that file, renders it, waits until the image stops changing, saves the render as
`~/BryceAssets/<name>_render.png` and returns it. The file is `~/BryceAssets/<name>.br3`, a normal scene you can open,
edit and save in Bryce.

Use `render=False` to write the file without opening Bryce.

```json
{
  "sky": {"base_rgb": [0.22, 0.27, 0.46], "horizon_rgb": [1, 0.52, 0.31], "haze": 0.16, "cloud_cover": 32,
          "fog": {"amount": 0.06, "thickness": 0.14, "rgb": [0.88, 0.64, 0.51]},
          "sun": {"azimuth_deg": 328, "elevation_deg": 7}},
  "camera": {"position": [135, 76, -218], "look_at": [0, 8, 15], "fov_deg": 50},
  "objects": [
    {"type": "water", "position": [0, 0, 0]},
    {"type": "terrain", "heightmap": "~/BryceAssets/alpine_valley_height.png", "size": [176, 56, 176]},
    {"type": "sphere", "position": [30, 15, 40], "size": [10, 10, 10], "color": [0.9, 0.2, 0.2]}
  ]
}
```

Object types: `terrain`, `sphere`, `cube`, `cylinder`, `cone`, `pyramid`, `torus`, `water`, `clouds`, `ground`,
`rock`, `square` and `mesh` (`"obj": path`). Units are the ones in Bryce's Object Attributes dialog, with Y up;
`position` is the centre of the object's bounding box, except for `mesh`, where it places the OBJ's origin.
Relative asset paths resolve against `~/BryceAssets`. `color`, `transparency`, `reflection` and `specular` (0..1)
override the object's material. Water with no overrides keeps Bryce's textured LowSmogg look. For an opaque sea,
use `"transparency": 0`, otherwise a terrain's flat floor shows through. `fov_deg` is the horizontal field of view;
Bryce stores a wider native angle, and the builder converts it. Setting `base_rgb`/`horizon_rgb` switches the sky to
Bryce's Custom Sky mode.

Each object is cloned from a prototype in `src/bryce_mcp/br3/templates/prototypes.br3`, a scene saved by Bryce 3.0.
The `.br3` format is reverse-engineered and documented in [`docs/br3-format.md`](docs/br3-format.md). The same
builder runs offline as `python -m bryce_mcp.br3.build spec.json out.br3`. Example specs are in [`examples/`](examples/):
[`island.json`](examples/island.json) uses `terrain_generate(name="isle", kind="island", seed=7)`, and
[`mesh.json`](examples/mesh.json) uses `~/BryceAssets/boulder_a.obj`, made with `rock_generate(name="boulder_a")`.

## Settings

| Setting | Default | What it does |
|---|---|---|
| `BRYCE_ASSETS` / `bryce_configure(assets=...)` | `~/BryceAssets` | Asset directory, also used for scene output and relative asset paths. |
| `BRYCE_EXE` / `bryce_configure(exe=...)` | Auto-detected | Points to the Bryce 3.0 executable. |
| `WINEPREFIX` / `bryce_configure(wineprefix=...)` | `~/.wine` | Selects the Wine prefix. |
| `bryce_configure(display_mode=..., screen=...)` | `xvfb`, `1600x1000` | Selects the private display mode and size. |
| `BRYCE_DISPLAY` | Unset | Uses an existing X display instead of starting one. |

## Why a private X display

On Wayland (sway here), XWayland delivers synthetic clicks to X windows only while your real mouse is over them, so driving
Bryce on the desktop would work or silently fail depending on where your cursor is, and it would take over your mouse.
The server starts its own X server instead:

- `display_mode: "xvfb"` (default): headless 1600x1000. You see Bryce through the screenshots the agent gets.
- `display_mode: "xwayland"`: the same private display, as a window on your desktop you can watch and use. On a tiling
  compositor, float it (sway: `for_window [app_id="org.freedesktop.Xwayland"] floating enable`) or its size follows the tile.
- `BRYCE_DISPLAY=:0`: drive an existing X display instead (plain X11 sessions).

The private display has no window manager. Wine parks X focus on an internal window there, so the tools target the newest
titled Bryce window (the open dialog) when focus is unknown, and clicks never raise windows (raising would bury modal dialogs).

## Using Bryce by touch

`touch/bryce-touch` opens Bryce for your own hands (not the agent) on a Wayland touchscreen. It runs a fullscreen
Xwayland at half the panel resolution, so every control is drawn twice as large, and starts `touch/touch-bridge`.
Wine turns finger touches into Windows pointer messages, which Bryce 3.0 ignores. The bridge grabs touch on that
display first and replays the first finger as the left mouse button. Extra fingers are ignored. Defaults:
`WINEPREFIX=~/.wine`, `BRYCE_DISPLAY=:91`. Set `BRYCE_SIZE=WxH` to choose another scale. The bridge is compiled
on first run and needs the Xlib, XInput 2.2 and XTest headers.

## Project layout

| Path | What it contains |
|---|---|
| [`src/bryce_mcp/server.py`](src/bryce_mcp/server.py) | MCP tools for assets, scenes and Bryce controls. |
| [`src/bryce_mcp/br3/`](src/bryce_mcp/br3/) | Builder, reader and writer for native `.br3` files. |
| [`examples/`](examples/) | Scene specs and scripts. |
| [`docs/br3-format.md`](docs/br3-format.md) | Notes on the reverse-engineered format. |
| [`touch/`](touch/) | Wayland touchscreen launcher and touch bridge. |

Runtime files:

- Config and recorded macros: `~/.config/bryce-mcp/config.json`
- Wine and display logs: `~/.cache/bryce-mcp/`

## License

[MIT](LICENSE)
