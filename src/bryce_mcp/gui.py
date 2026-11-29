"""Drive Bryce running under Wine through X11 (xdotool, ImageMagick `import`).

Bryce has no scripting API, so everything here is keyboard/mouse input plus screenshots.

Bryce runs on a private X display owned by this server, never on the user's desktop:
  * On Wayland, XWayland only delivers synthetic pointer events to X windows while the real mouse is over them,
    so clicks on the host display land or vanish depending on where the user's cursor is.
  * A private display also keeps the user's mouse and keyboard free, and its root window can be captured whole
    (menus and dialogs included), which a Wayland compositor does not allow.
display_mode "xvfb" (default) is headless; "xwayland" opens the private display as a visible window.
Set BRYCE_DISPLAY (e.g. ":0") to drive an existing display instead.

Coordinates are always relative to the target window's top-left corner, in screenshot pixels.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image as PILImage

CONFIG_PATH = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "bryce-mcp" / "config.json"
LOG_PATH = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "bryce-mcp" / "wine.log"

DISPLAY_MODES = ("xvfb", "xwayland")
DEFAULT_SCREEN = "1600x1000"

# Built-in macros use only Bryce 3.0 keyboard shortcuts. Menu items without a shortcut
# (File > Save As, File > Import Object…) need window-relative clicks, which differ per setup: record them with save_macro.
DEFAULT_MACROS: dict[str, list[dict]] = {
    "render": [{"key": "ctrl+r"}],
    "clear_and_render": [{"key": "ctrl+alt+r"}],
    "save_scene": [{"key": "ctrl+s"}],
    "open_scene": [{"key": "ctrl+o"}, {"wait_window": "open|^$", "new": True}, {"type": "{path}"}, {"key": "Return"}],
    "new_scene": [{"key": "ctrl+n"}],
}

STEP_KINDS = ("move", "click", "double_click", "right_click", "key", "type", "wait", "wait_window")


class GuiError(RuntimeError):
    pass


# --- config ----------------------------------------------------------------------

def load_config() -> dict:
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text())
    return {}


def save_config(cfg: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n")


def update_config(**values: object) -> dict:
    """Set keys; None leaves a key alone, "" removes it."""
    cfg = load_config()
    for k, v in values.items():
        if v is None:
            continue
        if v == "":
            cfg.pop(k, None)
        else:
            cfg[k] = v
    save_config(cfg)
    return cfg


def wineprefix() -> Path:
    return Path(os.environ.get("WINEPREFIX") or load_config().get("wineprefix") or Path.home() / ".wine").expanduser()


def find_exe() -> Path | None:
    explicit = os.environ.get("BRYCE_EXE") or load_config().get("exe")
    if explicit:
        p = Path(explicit).expanduser()
        return p if p.exists() else None
    # Bryce 3D 3.0 installs to C:\Bryce 3D by default; also accept a Program Files install.
    drive_c = wineprefix() / "drive_c"
    for base in (drive_c / "Bryce 3D", drive_c / "Program Files", drive_c / "Program Files (x86)"):
        if not base.is_dir():
            continue
        hits = [p for p in base.rglob("*.exe") if re.fullmatch(r"bryce 3d\.exe", p.name, re.I)]
        if hits:
            return min(hits, key=lambda p: len(p.parts))
    return None


def to_windows_path(path: Path) -> str:
    """Map a Linux path through the prefix's drive letters (dosdevices symlinks), longest mount first.
    Avoids `winepath`, which boots Wine on every call."""
    path = Path(path).expanduser().resolve()
    mounts: list[tuple[Path, str]] = []
    dosdevices = wineprefix() / "dosdevices"
    if dosdevices.is_dir():
        for link in dosdevices.iterdir():
            if re.fullmatch(r"[a-z]:", link.name) and link.is_symlink():
                mounts.append((link.resolve(), link.name.upper()))
    if not mounts:
        mounts = [(Path("/"), "Z:")]  # Wine's default mapping
    for root, drive in sorted(mounts, key=lambda m: len(m[0].parts), reverse=True):
        if path == root or root in path.parents:
            rel = path.relative_to(root)
            return drive + "\\" + "\\".join(rel.parts)
    raise GuiError(f"{path} is not reachable from any drive in {dosdevices}")


# --- private X display --------------------------------------------------------------------

def _need(tool: str) -> str:
    exe = shutil.which(tool)
    if not exe:
        raise GuiError(f"`{tool}` not found on PATH")
    return exe


def _socket(display: str) -> Path:
    return Path(f"/tmp/.X11-unix/X{display.lstrip(':').split('.')[0]}")


def _pid_alive(pid: object) -> bool:
    return isinstance(pid, int) and Path(f"/proc/{pid}").exists()


def ensure_display() -> str:
    """Return the X display Bryce lives on, starting the private server if needed."""
    explicit = os.environ.get("BRYCE_DISPLAY")
    if explicit:
        return explicit
    cfg = load_config()
    d = cfg.get("_display")
    if d and _pid_alive(cfg.get("_display_pid")) and _socket(d).exists():
        return d

    mode = cfg.get("display_mode", "xvfb")
    if mode not in DISPLAY_MODES:
        raise GuiError(f"display_mode must be one of {DISPLAY_MODES}, not {mode!r}")
    size = cfg.get("screen", DEFAULT_SCREEN)
    n = next(i for i in range(90, 200) if not _socket(f":{i}").exists() and not Path(f"/tmp/.X{i}-lock").exists())
    d = f":{n}"
    if mode == "xvfb":
        cmd = [_need("Xvfb"), d, "-screen", "0", f"{size}x24", "-nolisten", "tcp"]
    else:
        if not os.environ.get("WAYLAND_DISPLAY"):
            raise GuiError("display_mode 'xwayland' needs a Wayland session; use 'xvfb'")
        cmd = [_need("Xwayland"), d, "-geometry", size, "-decorate"]
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    log = (LOG_PATH.parent / "display.log").open("ab")
    proc = subprocess.Popen(cmd, stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
    deadline = time.monotonic() + 10
    while not _socket(d).exists():
        if proc.poll() is not None or time.monotonic() > deadline:
            raise GuiError(f"{cmd[0]} failed to start on {d}; see {LOG_PATH.parent / 'display.log'}")
        time.sleep(0.1)
    update_config(_display=d, _display_pid=proc.pid)
    return d


def display_env() -> dict[str, str]:
    env = dict(os.environ)
    env["DISPLAY"] = ensure_display()
    return env


def wine_env() -> dict[str, str]:
    env = display_env()
    env["WINEPREFIX"] = str(wineprefix())
    env.setdefault("WINEDEBUG", "-all")
    return env


def _x(*args: str, timeout: float = 10) -> str:
    r = subprocess.run([_need("xdotool"), *args], capture_output=True, text=True, timeout=timeout, env=display_env())
    if r.returncode != 0 and r.stderr.strip():
        raise GuiError(f"xdotool {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip()


def stop_display() -> str:
    cfg = load_config()
    pid = cfg.get("_display_pid")
    if not _pid_alive(pid):
        return "no private display running"
    os.kill(pid, 15)
    update_config(_display="", _display_pid="")
    return f"stopped private display {cfg.get('_display')}"


# --- windows -------------------------------------------------------------------------

@dataclass
class Window:
    id: int  # 0 = the whole screen (see screen())
    title: str
    x: int
    y: int
    width: int
    height: int


def _window_info(wid: int) -> Window | None:
    try:
        title = _x("getwindowname", str(wid))
        geo = _x("getwindowgeometry", "--shell", str(wid))
    except GuiError:
        return None
    vals = dict(line.split("=", 1) for line in geo.splitlines() if "=" in line)
    return Window(wid, title, int(vals.get("X", 0)), int(vals.get("Y", 0)), int(vals.get("WIDTH", 0)), int(vals.get("HEIGHT", 0)))


def windows() -> list[Window]:
    """Visible windows belonging to Bryce (main window, dialogs, open menus), largest first.
    Matched by WM class: Wine sets it to the executable name, so untitled menus and 'Open' dialogs match too."""
    ids: set[int] = set()
    patterns = ["bryce"]
    exe = find_exe()
    if exe is not None:
        patterns.append(re.escape(exe.name))
    for p in patterns:
        out = _x("search", "--onlyvisible", "--class", p)
        ids.update(int(w) for w in out.split())
    wins = [w for w in (_window_info(i) for i in ids) if w and w.width > 1 and w.height > 1]
    return sorted(wins, key=lambda w: w.width * w.height, reverse=True)


def screen() -> Window:
    """Pseudo-window (id 0) covering the whole private display: for installers and anything that is not Bryce."""
    w, h = (int(v) for v in _x("getdisplaygeometry").split())
    return Window(0, "screen", 0, 0, w, h)


def _active() -> int | None:
    # Private displays have no window manager, so _NET_ACTIVE_WINDOW is unavailable; fall back to input focus.
    for args in (("getactivewindow",), ("getwindowfocus", "-f")):
        try:
            return int(_x(*args))
        except (GuiError, ValueError):
            continue
    return None


def resolve_window(window: str | int | None = None) -> Window:
    """None: the focused window if it is Bryce's, else the newest titled Bryce window (an open dialog, which is
    modal and on top), else the main one.
    'screen': the whole display. int: X window id. str: regex matched against Bryce window titles."""
    if window == "screen":
        return screen()
    wins = windows()
    if not wins:
        raise GuiError("no Bryce window found; launch it (bryce_launch), or use window='screen' for other windows")
    if isinstance(window, int) or (isinstance(window, str) and window.isdigit()):
        wid = int(window)
        for w in wins:
            if w.id == wid:
                return w
        raise GuiError(f"window {wid} is not a visible Bryce window")
    if isinstance(window, str) and window:
        rx = re.compile(window, re.I)
        for w in wins:
            if rx.search(w.title):
                return w
        raise GuiError(f"no Bryce window title matches {window!r}; open: {[w.title for w in wins]}")
    active = _active()
    for w in wins:
        if w.id == active:
            return w
    # Without a window manager Wine parks X focus on an internal window, so fall back to creation order:
    # X window ids grow as windows are created, and the newest titled one is the dialog in front.
    titled = [w for w in wins if w.title]
    return max(titled, key=lambda w: w.id) if titled else wins[0]


def focus(w: Window) -> None:
    # Re-focusing an already focused window closes Wine's open menus, which would break menu navigation.
    # Focus only: raising (or windowactivate, which raises) would put the main window over every palette and dialog.
    if w.id == 0 or _active() == w.id:
        return
    _x("windowfocus", str(w.id))
    time.sleep(0.15)


def screenshot(w: Window) -> bytes:
    """PNG of the screen area covered by `w`, so open menus and dialogs on top of it are included.
    The area grows right/down to cover smaller Bryce windows (menus, dialogs) that overlap `w` and stick out past
    its edge; the top-left corner stays at `w`'s origin, so pixel coordinates remain window-relative."""
    r = subprocess.run([_need("import"), "-silent", "-window", "root", "png:-"], capture_output=True, timeout=20, env=display_env())
    if r.returncode != 0 or not r.stdout:
        raise GuiError(f"screenshot failed: {r.stderr.decode(errors='replace').strip()}")
    img = PILImage.open(io.BytesIO(r.stdout)).convert("RGB")
    right, bottom = w.x + w.width, w.y + w.height
    if w.id != 0:
        for o in windows():
            smaller = o.width * o.height < w.width * w.height
            if smaller and o.x < right and o.y < bottom and o.x + o.width > w.x and o.y + o.height > w.y:
                right, bottom = max(right, o.x + o.width), max(bottom, o.y + o.height)
    box = (max(w.x, 0), max(w.y, 0), min(right, img.width), min(bottom, img.height))
    buf = io.BytesIO()
    img.crop(box).save(buf, "PNG")
    return buf.getvalue()


def _move_pointer(w: Window, x: int, y: int) -> None:
    sw, sh = (int(v) for v in _x("getdisplaygeometry").split())
    if x < 0 or y < 0 or w.x + x >= sw or w.y + y >= sh:
        raise GuiError(f"({x}, {y}) relative to {w.title!r} is off the {sw}x{sh} screen")
    if w.id == 0:
        _x("mousemove", str(x), str(y))
    else:
        _x("mousemove", "--window", str(w.id), str(x), str(y))


def click(w: Window, x: int, y: int, button: int = 1, repeat: int = 1) -> None:
    # Focusing here would raise `w` over a menu or modal. Let X deliver the click to the topmost window.
    _move_pointer(w, x, y)
    time.sleep(0.08)
    _x("click", "--repeat", str(repeat), "--delay", "90", str(button))


def key(w: Window, combo: str) -> None:
    focus(w)
    _x("key", "--clearmodifiers", *combo.split())


def type_text(w: Window, text: str) -> None:
    focus(w)
    _x("type", "--clearmodifiers", "--delay", "25", text, timeout=max(10, len(text) * 0.1))


def wait_window(pattern: str, timeout: float = 15.0, *, exclude: set[int] | None = None) -> Window:
    rx = re.compile(pattern, re.I)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for w in windows():
            if (exclude is None or w.id not in exclude) and rx.search(w.title):
                return w
        time.sleep(0.3)
    qualifier = "newly visible " if exclude is not None else ""
    raise GuiError(f"timed out after {timeout}s waiting for a {qualifier}Bryce window matching /{pattern}/")


# --- lifecycle -----------------------------------------------------------------------

def _spawn_wine(args: list[str], cwd: Path) -> subprocess.Popen:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    log = LOG_PATH.open("ab")
    return subprocess.Popen([_need("wine"), *args], cwd=cwd, env=wine_env(), stdout=log, stderr=log,
                            stdin=subprocess.DEVNULL, start_new_session=True)


def _bryce_pids(exe: Path) -> list[int]:
    """PIDs of Bryce processes running in this Wine prefix (matched by WINEPREFIX and executable name)."""
    prefix = str(wineprefix())
    pids = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            cmdline = (proc / "cmdline").read_bytes()
            environ = (proc / "environ").read_bytes().split(b"\0")
        except OSError:
            continue
        if exe.name.encode() in cmdline and f"WINEPREFIX={prefix}".encode() in environ:
            pids.append(int(proc.name))
    return pids


def _stop_bryce(exe: Path, timeout: float = 10.0) -> None:
    """Terminate only Bryce, leaving every other program in the prefix running."""
    pids = _bryce_pids(exe)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in pids:
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and any(Path(f"/proc/{p}").exists() for p in pids):
            time.sleep(0.2)
        pids = [p for p in pids if Path(f"/proc/{p}").exists()]
        if not pids:
            break
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and windows():
        time.sleep(0.2)


def launch(wait: float = 90.0, scene: Path | None = None) -> Window:
    """Start Bryce, or return its main window if it is running. With `scene`, Bryce is restarted with that file
    on its command line: Bryce 3.0 opens a scene passed as argument, which is far more reliable than File > Open.
    Only the Bryce process is restarted; other programs in the Wine prefix keep running."""
    exe = find_exe()
    if exe is None:
        raise GuiError(f"Bryce executable not found under {wineprefix() / 'drive_c'}; install it (bryce_install) or set BRYCE_EXE")
    if scene is None:
        existing = windows()
        if existing:
            return existing[0]
        args = [str(exe)]
    else:
        scene = Path(scene).expanduser()
        if not scene.is_file():
            raise GuiError(f"{scene} is not a scene file")
        args = [str(exe), to_windows_path(scene)]  # resolve before stopping the running Bryce
        if windows():
            _stop_bryce(exe)
    proc = _spawn_wine(args, exe.parent)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        wins = windows()
        if wins and wins[0].width > 300:
            time.sleep(1.0)  # let the UI finish drawing
            return windows()[0]
        if proc.poll() is not None and proc.returncode != 0:
            raise GuiError(f"wine exited with code {proc.returncode}; see {LOG_PATH}")
        time.sleep(0.5)
    raise GuiError(f"Bryce window did not appear within {wait}s; see {LOG_PATH}")


def run_installer(installer: Path) -> int:
    installer = Path(installer).expanduser().resolve()
    if not installer.exists():
        raise GuiError(f"{installer} does not exist")
    args = ["msiexec", "/i", str(installer)] if installer.suffix.lower() == ".msi" else [str(installer)]
    return _spawn_wine(args, installer.parent).pid


def quit_bryce(force: bool = False) -> str:
    if force:
        subprocess.run([_need("wineserver"), "-k"], env=wine_env(), timeout=20)
        return "killed all processes in the Wine prefix"
    wins = windows()
    if not wins:
        return "Bryce is not running"
    key(wins[0], "alt+F4")
    return "sent Alt+F4 to the main window (Bryce may ask to save)"


# --- macros -------------------------------------------------------------------------------

def macros() -> dict[str, list[dict]]:
    return {**DEFAULT_MACROS, **load_config().get("macros", {})}


def validate_steps(steps: list[dict]) -> None:
    for i, s in enumerate(steps):
        kinds = [k for k in s if k in STEP_KINDS]
        if len(kinds) != 1:
            raise GuiError(f"step {i} must have exactly one of {STEP_KINDS}: {s}")
        k = kinds[0]
        if k in ("move", "click", "double_click", "right_click"):
            v = s[k]
            if not (isinstance(v, list) and len(v) == 2 and all(isinstance(n, int) for n in v)):
                raise GuiError(f"step {i}: {k} needs [x, y] integers")


def save_macro(name: str, steps: list[dict]) -> None:
    validate_steps(steps)
    cfg = load_config()
    cfg.setdefault("macros", {})[name] = steps
    save_config(cfg)


def delete_macro(name: str) -> bool:
    cfg = load_config()
    found = cfg.get("macros", {}).pop(name, None) is not None
    save_config(cfg)
    return found


def run_macro(name: str, params: dict[str, str] | None = None) -> list[str]:
    steps = macros().get(name)
    if steps is None:
        raise GuiError(f"no macro named {name!r}; known: {sorted(macros())}")
    params = params or {}
    log: list[str] = []
    main = resolve_window(None)
    # Bryce 3.0's file dialogs have no X11 title. Match a new window, not an existing untitled palette.
    existing = {w.id for w in windows()} if any("wait_window" in s and s.get("new") for s in steps) else None
    for s in steps:
        target = resolve_window(s["window"]) if s.get("window") else None
        if "move" in s:
            x, y = s["move"]
            w = target or main
            _move_pointer(w, x, y)
            log.append(f"move ({x}, {y}) in {w.title!r}")
        elif any(k in s for k in ("click", "double_click", "right_click")):
            k = next(k for k in ("click", "double_click", "right_click") if k in s)
            x, y = s[k]
            w = target or main
            click(w, x, y, button=3 if k == "right_click" else 1, repeat=2 if k == "double_click" else 1)
            log.append(f"{k} ({x}, {y}) in {w.title!r}")
        elif "key" in s:
            key(target or resolve_window(None), s["key"])
            log.append(f"key {s['key']}")
        elif "type" in s:
            try:
                text = s["type"].format(**params)
            except KeyError as e:
                raise GuiError(f"macro {name!r} needs parameter {e}") from None
            type_text(target or resolve_window(None), text)
            log.append(f"type {text!r}")
        elif "wait" in s:
            time.sleep(float(s["wait"]))
            log.append(f"wait {s['wait']}s")
        elif "wait_window" in s:
            found = wait_window(s["wait_window"], float(s.get("timeout", 15)), exclude=existing if s.get("new") else None)
            focus(found)
            log.append(f"window {found.title!r} appeared")
        time.sleep(float(s.get("pause", 0.2)))
    return log
