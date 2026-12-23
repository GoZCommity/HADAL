"""Tanto desktop entry point: one window, one tray icon, one loopback server."""
import ctypes, os, sys, threading, time
from ctypes import wintypes as W
if sys.stdout is None: sys.stdout = sys.stderr = open(os.devnull, "w")
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
except OSError: pass
ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("tanto.toolbox")
if len(sys.argv) > 2 and sys.argv[1] == "--selftest":
    import selftest; selftest.run(sys.argv[2])
import webview
from core import TMP, emit, save_settings, settings
import server


def own_window():
    """The running copy's window. The title isn't enough: Explorer has one called Tanto too when that folder is open."""
    u = ctypes.windll.user32; u.FindWindowExW.restype = ctypes.c_void_p; h = None; name = ctypes.create_unicode_buffer(99)
    while h := u.FindWindowExW(None, ctypes.c_void_p(h), None, "Tanto"):
        if u.GetClassNameW(W.HWND(h), name, 99) and name.value.startswith("WindowsForms"): return h


def main():
    # one copy at a time: a second launch just brings the first window forward
    k32 = ctypes.WinDLL("kernel32", use_last_error=True); k32.CreateMutexW(None, False, "Tanto-single" + os.environ.get("TANTO_TAG", ""))
    quietly = "--tray" in sys.argv  # started with Windows: wait in the tray
    files = [os.path.abspath(a) for a in sys.argv[1:] if os.path.exists(a)]  # from "Open in Tanto" in Explorer
    if ctypes.get_last_error() == 183:
        if files: server.auto.hand_over(files)
        if h := own_window(): ctypes.windll.user32.ShowWindow(W.HWND(h), 9); ctypes.windll.user32.SetForegroundWindow(W.HWND(h))
        return
    s, url = server.serve(int(os.environ.get("PORT", 0))); server.auto.announce(s.server_address[1], server.KEY); server.auto.start(); show = server.boot_hotkeys(); threading.Thread(target=server.sweep, daemon=True).start()
    pos = {"width": 1280, "height": 840}
    try:  # open where it was last time, if that screen is still there
        x, y, ww, hh = (int(v) for v in settings["win"])
        if any(m["left"] - 20 <= x < m["left"] + m["width"] - 120 and m["top"] - 20 <= y < m["top"] + m["height"] - 80 for m in server.C.monitors()[1:]): pos = {"x": x, "y": y, "width": max(380, ww), "height": max(560, hh)}
    except (TypeError, ValueError): pass
    w = webview.create_window("Tanto", url, **pos, min_size=(380, 560), background_color="#04060d" if server.prefs.dark() else "#e6ecfb", hidden=quietly, text_select=True)
    server.window = w; quitting = threading.Event(); icon = None
    server.update.quit_app = lambda: (quitting.set(), w.destroy()); threading.Thread(target=server.update.watch, daemon=True).start(); threading.Thread(target=server.update.autoget, daemon=True).start()

    server.prefs.window = w; w.events.shown += lambda: server.prefs.chrome()

    # The page posts dropped files itself. pywebview's own drag events copy the whole page on every mouse move, which freezes it.
    from webview.dom import _dnd_state
    _dnd_state["num_listeners"] = 1
    def dropped(names):
        end = time.time() + 3
        while time.time() < end and len(_dnd_state["paths"]) < len(names): time.sleep(.02)
        p = [x[1] for x in _dnd_state["paths"]]; _dnd_state["paths"] = []; return server.fileinfo([x for x in p if os.path.exists(x)])
    server.API["dropped"] = dropped
    if files: w.events.loaded += lambda: threading.Timer(1, lambda: server.auto.opened(files)).start()

    def remember():
        h = W.HWND(w.native.Handle.ToInt64()); r = W.RECT(); u = ctypes.windll.user32
        if not u.IsIconic(h) and not u.IsZoomed(h) and not w.on_top and u.GetWindowRect(h, ctypes.byref(r)): k = u.GetDpiForWindow(h) / 96; save_settings({"win": [r.left, r.top, round((r.right - r.left) / k), round((r.bottom - r.top) / k)]})

    def closing():
        try: remember()
        except Exception: pass
        if settings.get("tray") and icon and not quitting.is_set(): threading.Thread(target=w.hide, daemon=True).start(); return False
    w.events.closing += closing

    def tray():
        nonlocal icon
        import pystray; from PIL import Image
        def bye(*_): quitting.set(); w.destroy()
        icon = pystray.Icon("Tanto", Image.open(server.UI / "icon.png"), "Tanto", pystray.Menu(pystray.MenuItem("Open Tanto", lambda: show(), default=True), pystray.MenuItem("Save clip", lambda: safe(server.C.clips.save)), pystray.MenuItem("Screenshot", lambda: threading.Thread(target=server.shot, daemon=True).start()), pystray.MenuItem("Quit", bye))); icon.run()
    def safe(f):
        try: f()
        except server.UserError as e: server.C.toast(str(e))
    threading.Thread(target=tray, daemon=True).start()

    def auto():
        if settings.get("clip_auto"): time.sleep(2); safe(lambda: server.C.clips.start({"seconds": settings["clip_seconds"], "fps": settings["clip_fps"], "mic": settings["clip_mic"]}))
    threading.Thread(target=auto, daemon=True).start()
    webview.start(private_mode=False, storage_path=str(TMP / "web"))
    if icon: icon.stop()
    server.cleanup(); os._exit(0)


if __name__ == "__main__": main()
