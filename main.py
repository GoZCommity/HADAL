"""HADAL desktop entry point: one window, one tray icon, one loopback server."""
import ctypes, os, sys, threading, time
from ctypes import wintypes as W
if sys.stdout is None: sys.stdout = sys.stderr = open(os.devnull, "w")
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
except OSError: pass
ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("hadal.toolbox")
if len(sys.argv) > 2 and sys.argv[1] == "--selftest":
    import selftest; selftest.run(sys.argv[2])
import webview
from core import TMP, emit, settings
import server


def main():
    # one copy at a time: a second launch just brings the first window forward
    k32 = ctypes.WinDLL("kernel32", use_last_error=True); k32.CreateMutexW(None, False, "HADAL-single" + os.environ.get("HADAL_TAG", ""))
    if ctypes.get_last_error() == 183:
        h = ctypes.windll.user32.FindWindowW(None, "HADAL")
        if h: ctypes.windll.user32.ShowWindow(W.HWND(h), 9); ctypes.windll.user32.SetForegroundWindow(W.HWND(h))
        return
    _, url = server.serve(int(os.environ.get("PORT", 0))); show = server.boot_hotkeys(); threading.Thread(target=server.sweep, daemon=True).start()
    w = webview.create_window("HADAL", url, width=1280, height=840, min_size=(380, 560), background_color="#000000", text_select=True)
    server.window = w; quitting = threading.Event(); icon = None
    server.update.quit_app = lambda: (quitting.set(), w.destroy()); threading.Thread(target=server.update.watch, daemon=True).start()

    def dark():
        h = W.HWND(w.native.Handle.ToInt64()); D = ctypes.windll.dwmapi.DwmSetWindowAttribute
        for a, v in ((20, 1), (35, 0x000000), (36, 0xFFFFFF), (34, 0x2A1408)): D(h, a, ctypes.byref(ctypes.c_int(v)), 4)
    w.events.shown += dark

    def drops():
        from webview.dom import DOMEventHandler
        def on_drop(e):
            p = [f.get("pywebviewFullPath") for f in e.get("dataTransfer", {}).get("files", [])]; p = [x for x in p if x]
            if p: emit("drop", paths=p)
        w.dom.document.events.dragover += DOMEventHandler(lambda e: None, True, True); w.dom.document.events.drop += DOMEventHandler(on_drop, True, True)
    w.events.loaded += drops

    def closing():
        if settings.get("tray") and icon and not quitting.is_set(): threading.Thread(target=w.hide, daemon=True).start(); return False
    w.events.closing += closing

    def tray():
        nonlocal icon
        import pystray; from PIL import Image
        def bye(*_): quitting.set(); w.destroy()
        icon = pystray.Icon("HADAL", Image.open(server.UI / "icon.png"), "HADAL", pystray.Menu(pystray.MenuItem("Open HADAL", lambda: show(), default=True), pystray.MenuItem("Save clip", lambda: safe(server.C.clips.save)), pystray.MenuItem("Screenshot", lambda: threading.Thread(target=server.shot, daemon=True).start()), pystray.MenuItem("Quit", bye))); icon.run()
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
