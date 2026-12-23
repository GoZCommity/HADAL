"""Settings that reach outside the app: theme, starting with Windows, storage use, backup and reset."""
import ctypes, json, os, shutil, sys, winreg as R
from pathlib import Path
from core import *
import core

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
KINDS = ("Clips", "Recordings", "Screenshots", "Video", "Audio", "Images", "Downloads", "Documents", "Files", "From phone")
window = None

def dark():
    """Whether the interface is dark right now, following Windows when asked to."""
    if settings.get("theme") != "auto": return settings.get("theme") != "light"
    try:
        with R.OpenKey(R.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k: return not R.QueryValueEx(k, "AppsUseLightTheme")[0]
    except OSError: return True

def chrome():
    """Paints the window's title bar to match the theme."""
    if not window: return dark()
    from ctypes import wintypes as W
    d = dark(); h = W.HWND(window.native.Handle.ToInt64()); f = ctypes.windll.dwmapi.DwmSetWindowAttribute
    bg, fg = (0x0D0604, 0xF4F7FF) if d else (0xFBECE6, 0x1F0C07)  # these are BGR
    for a, v in ((20, int(d)), (35, bg), (36, fg), (34, bg)): f(h, a, ctypes.byref(ctypes.c_int(v)), 4)
    return d

def autostart(on=None):
    if on is not None:
        if not getattr(sys, "frozen", False): raise UserError("This works once Tanto is installed.")
        with R.CreateKey(R.HKEY_CURRENT_USER, RUN) as k:
            if on: R.SetValueEx(k, "Tanto", 0, R.REG_SZ, f'"{sys.executable}" --tray')
            else:
                try: R.DeleteValue(k, "Tanto")
                except FileNotFoundError: pass
    try:
        with R.OpenKey(R.HKEY_CURRENT_USER, RUN) as k: return sys.executable.lower() in R.QueryValueEx(k, "Tanto")[0].lower()
    except FileNotFoundError: return False

def usage():
    root, out = Path(settings["out"]), []
    for kind in KINDS:
        n = b = 0
        for d, _, files in os.walk(root / kind):
            for f in files:
                try: b += os.stat(os.path.join(d, f)).st_size; n += 1
                except OSError: pass
        if n: out.append({"kind": kind, "bytes": b, "files": n})
    try: free = shutil.disk_usage(root).free
    except OSError: free = None
    return {"kinds": out, "free": free}

def export():
    p = outpath("Files", "Tanto settings", ".json"); keep = {k: v for k, v in settings.items() if k not in ("win", "recent")}
    p.write_text(json.dumps({"tanto": 1, "settings": keep}, indent=1, ensure_ascii=False), "utf-8"); return str(p)

def restore(path):
    try: d = json.loads(Path(path).read_text("utf-8")); new = d["settings"]; assert d["tanto"] == 1 and isinstance(new, dict)
    except (OSError, ValueError, KeyError, TypeError, AssertionError): raise UserError("That isn't a Tanto settings file.")
    good = {k: v for k, v in new.items() if k in DEFAULTS and k not in ("win", "recent") and (DEFAULTS[k] is None or type(v) is type(DEFAULTS[k]) or isinstance(v, (int, float)) and isinstance(DEFAULTS[k], (int, float)))}
    if "out" in good and not Path(good["out"]).is_dir(): del good["out"]
    if "hotkeys" in good: good["hotkeys"] = {**DEFAULTS["hotkeys"], **{k: str(v) for k, v in good["hotkeys"].items() if k in DEFAULTS["hotkeys"]}}
    save_settings(good); return len(good)

def reset():
    """Everything back to how it came, except the folder and what the person made: recipes, sounds, notes."""
    fresh = json.loads(json.dumps(DEFAULTS)); save_settings({k: v for k, v in fresh.items() if k not in ("out", "recipes", "watch", "sounds", "store", "win")}); return True
