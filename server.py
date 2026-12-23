"""Loopback-only HTTP server: serves the interface and turns /api calls into tool runs."""
import http.server, inspect, json, mimetypes, os, secrets, subprocess, sys, threading, time, traceback, urllib.parse
from pathlib import Path
from core import *
import auto, capture, extras, images, media, net, prefs, studio, system, update

KEY = os.environ.get("TANTO_KEY") or secrets.token_urlsafe(18)
UI = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "ui"
window = None  # set by main when running as a desktop app
mimetypes.add_type("text/javascript", ".js"); mimetypes.add_type("image/svg+xml", ".svg"); mimetypes.add_type("font/woff2", ".woff2")

def tool_fn(tool, files, o):
    S = system
    table = {"dl": lambda j: net.download(j, o), "zip": lambda j: S.zip_make(j, files, o), "unzip": lambda j: S.zip_open(j, files, o), "hash": lambda j: S.hashes(j, files), "tts": lambda j: capture.speak(j, o), "speed": lambda j: net.speedtest(j, o), "moments": lambda j: extras.moments(j, files[0], o), "tempo": lambda j: extras.tempo(files[0]),
             "diskmap": lambda j: S.diskmap(j, o.get("dir")), "bigfiles": lambda j: S.bigfiles(j, o.get("dir"), o.get("mb"), o.get("days")), "dupes": lambda j: S.dupes(j, o.get("dir"), o.get("kb")), "empties": lambda j: S.empties(j, o.get("dir"))}
    if tool in media.OPS: return lambda j: media.OPS[tool](j, files, o)
    if tool in images.FX: return lambda j: images.run(j, tool, files, o)
    if tool in images.MULTI: return lambda j: images.MULTI[tool](j, files, o)
    if tool.startswith("pdf"): return lambda j: S.pdf(j, tool, files, o)
    if tool in table: return table[tool]
    raise UserError("Unknown tool.")
auto.tool_fn = tool_fn


def run_tool(tool, files=None, opts=None, title=None):
    files = [str(f) for f in files or []]
    for f in files:
        if not os.path.exists(f): raise UserError(f"File not found: {Path(f).name}")
    return start_job(tool, title or tool, tool_fn(tool, files, opts or {})).view()


def shot(mode="region", delay=0, copy=True):
    if delay: time.sleep(min(30, float(delay)))
    if mode == "region":
        r = capture.pick("region")
        if not r: return None
        im = r[1]
    elif mode == "window":
        h = capture.u32.GetForegroundWindow(); from ctypes import wintypes as W; import ctypes; rc = W.RECT(); ctypes.windll.dwmapi.DwmGetWindowAttribute(W.HWND(h), 9, ctypes.byref(rc), 16); im = capture.grab(0, {"x": rc.left, "y": rc.top, "w": max(1, rc.right - rc.left), "h": max(1, rc.bottom - rc.top)})
    elif mode == "all": im = capture.grab(0)
    else: im = capture.grab(int(mode) if str(mode).isdigit() else 1)
    p = outpath("Screenshots", "Shot " + stamp(), ".png"); im.save(p)
    if copy: system.clip_image(im)
    capture.toast("Screenshot copied" if copy else "Screenshot saved"); j = start_job("shot", "Screenshot", lambda _: [p]); return {"path": str(p), "job": j.id, "w": im.width, "h": im.height}


def scr_ocr(lang=None, to=None, region=None, last=None):
    """Reads text off the screen. With a region it re-reads that area quietly, for live translation."""
    r = (region, capture.grab(region=region)) if region else capture.pick("region")
    if not r: return None
    t = capture.ocr(r[1], lang)
    if region and (not t.strip() or t == last): return {"same": True}
    if not t.strip(): raise UserError("No text found there.")
    if to: return {"src": t, "region": r[0], **net.translate(t, to)}
    system.clip_set(t); capture.toast("Text copied"); return {"text": t}

def scr_qr():
    r = capture.pick("region")
    if not r: return None
    t = images.read_qr(r[1])
    if not t: raise UserError("No QR code found there.")
    return {"codes": t}

def scr_color():
    r = capture.pick("color")
    if not r: return None
    system.clip_set(r[0]); return {"hex": r[0]}

def native():
    if not window: raise UserError("File dialogs only work in the desktop app.")
    return window
def pick_files(folder=False, multi=True, types=None):
    import webview
    w = native()
    r = w.create_file_dialog(webview.FileDialog.FOLDER) if folder else w.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=multi, file_types=tuple(types or ["All files (*.*)"]))
    return list(r or [])

def reveal(path):
    p = Path(path)
    if not p.exists(): raise UserError("That file has been moved or deleted.")
    subprocess.Popen(["explorer", str(p)] if p.is_dir() else f'explorer /select,"{p}"'); return True

RISKY = {".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".scr", ".lnk", ".com", ".reg", ".hta", ".jar"}
def open_path(path):
    if not os.path.exists(path): raise UserError("That file has been moved or deleted.")
    if Path(path).suffix.lower() in RISKY: return reveal(path)
    os.startfile(path); return True

def picture_save(path, name):
    """Moves a picture the page has drawn from the work folder to Images."""
    s = Path(path).resolve()
    if (TMP / "in").resolve() not in s.parents: raise UserError("That picture isn't Tanto's to move.")
    p = outpath("Images", name, ".png"); __import__("shutil").move(str(s), str(p)); return start_job("markup", "Mark up", lambda _: [p]).view()

def fileinfo(paths):
    r = []
    for p in paths:
        q = Path(p)
        if q.exists(): r.append({"path": str(q), "name": q.name, "size": q.stat().st_size if q.is_file() else 0, "dir": q.is_dir()})
    return r

def library():
    r = []; root = Path(settings["out"])
    for d in ("Clips", "Recordings", "Screenshots", "Video", "Audio", "Images", "Downloads", "Documents", "Files", "From phone"):
        if (root / d).is_dir(): r += [{"path": e.path, "name": e.name, "size": e.stat().st_size, "time": e.stat().st_mtime, "dir": e.is_dir(), "kind": d} for e in os.scandir(root / d)]
    return sorted(r, key=lambda x: -x["time"])[:400]

def set_hotkeys(keys):
    settings["hotkeys"].update({k: v for k, v in keys.items() if k in DEFAULTS["hotkeys"]}); save_settings(); return {"bad": capture.hotkeys.reload()}

def compact(on):
    w = native(); w.resize(400, 760) if on else w.resize(1280, 840); w.on_top = bool(on); return True

def clip_start(**o):
    capture.clips.start(o); return capture.state()

C = capture
API = {
    "boot": lambda: {"update": update.state, "settings": settings, "native": bool(window), "ffmpeg": bool(FFMPEG and FFPROBE), "state": C.state(), "menu": auto.menu(), "autostart": prefs.autostart(), "bad": C.hotkeys.bad, "home": str(Path.home()), "monitors": C.monitors()[1:], "jobs": [j.view() for j in reversed(jobs.values())]},
    "update_check": update.check, "update_install": update.install, "get_ffmpeg": update.get_ffmpeg, "ffmpeg_job": lambda: (lambda j: j and j.view())(update.ffmpeg_job()), "weblink": lambda url: weblink(url),
    "settings": lambda patch: save_settings(patch), "store": lambda key, value: (settings["store"].__setitem__(key, value), save_settings())[0], "hotkeys": set_hotkeys,
    "run": run_tool, "jobs": lambda: [j.view() for j in reversed(jobs.values())], "job": lambda id: jobs[id].view() if id in jobs else None, "cancel": lambda id: jobs[id].cancel() if id in jobs else None,
    "pick": pick_files, "reveal": reveal, "open": open_path, "fileinfo": fileinfo, "library": library, "compact": compact, "probe": media.mediainfo, "copyfile": lambda paths: system.clip_files(paths), "copyimage": lambda path: system.clip_image(images.load(path)), "recycle": lambda paths: system.recycle(paths),
    "encoder": hw_encoder, "monitors": lambda: C.monitors()[1:], "rec_start": lambda **o: C.recorder.start(o), "rec_stop": lambda: C.recorder.stop(), "clip_start": clip_start, "clip_stop": lambda: C.clips.stop(), "clip_save": lambda seconds=None: C.clips.save(seconds), "state": C.state, "lapse_start": lambda **o: C.lapse_start(o), "lapse_stop": C.lapse_stop,
    "shot": shot, "scr_ocr": scr_ocr, "scr_qr": scr_qr, "scr_color": scr_color, "scr_region": lambda: (lambda r: r and r[0])(C.pick("region")), "ruler": lambda: (lambda r: r and r[0])(C.pick("ruler")), "pin": lambda path=None: C.pin(images.load(path)) if path else (lambda r: r and C.pin(r[1]))(C.pick("region")), "unpin": C.unpin, "crosshair": lambda **o: C.crosshair(o),
    "ocr": lambda path, lang=None: {"text": C.ocr(images.load(path), lang)}, "ocr_langs": C.ocr_langs, "voices": C.voices, "mixer": C.mixer, "volume": C.set_volume, "click_start": lambda **o: C.clicker.start(o), "click_stop": lambda: C.clicker.stop(),
    "cursor": lambda: (lambda p: (C.u32.GetCursorPos(__import__("ctypes").byref(p)), {"x": p.x, "y": p.y})[1])(__import__("ctypes").wintypes.POINT()),
    "iinfo": images.info, "palette": images.palette, "ascii": images.ascii_art, "qr_read": lambda path: images.read_qr(images.load(path)),
    "stats": system.stats, "processes": system.processes, "kill": system.kill, "specs": system.specs, "sort_plan": system.sort_plan, "sort_run": system.sort_run, "rename_plan": system.rename_plan, "rename_run": system.rename_run, "undo": system.undo, "apps": system.apps, "uninstall": system.uninstall, "startup": system.startup, "temp": lambda clean=False: system.temp_scan(clean), "windows": system.windows, "pin_window": system.pin_window, "opacity": system.opacity, "gamma": system.gamma, "awake": system.awake, "awake_on": lambda: system._awake.is_set(), "power": system.power, "power_state": system.power_state, "power_cancel": system.power_cancel, "clip_set": system.clip_set, "clip_watch": system.clip_watch, "clip_history": system.clip_history, "clip_clear": lambda: system.history.clear(),
    "phone": net.phone.state, "phone_start": net.phone.start, "phone_stop": net.phone.stop, "phone_share": net.phone.share, "phone_unshare": net.phone.unshare, "qr": net.qr_svg, "qr_file": lambda **o: start_job("qr", "QR code", lambda j: [net.qr_file(o)]).view(), "translate": net.translate, "ping": net.ping, "site": net.site, "dns": net.dns, "netinfo": net.netinfo, "currency": net.currency, "weather": net.weather,
    "recipe_run": lambda files, steps, name="Recipe": auto.recipe_run(files, steps, name).view(), "watches": auto.watches, "opened": auto.opened, "menu": auto.menu, "draw": auto.draw_screen, "bar": lambda **o: auto.bar(o),
    "outputs": auto.outputs, "sound_play": auto.sound_play, "sound_stop": auto.sound_stop, "sound_keys": lambda: {"bad": C.hotkeys.reload()}, "sounds_on": lambda: list(auto._play),
    "picture_save": picture_save, "pdf_count": system.pdf_count, "speech": studio.have, "peaks": media.peaks, "playable": media.playable, "chrome": prefs.chrome, "autostart": prefs.autostart, "usage": prefs.usage, "settings_export": prefs.export, "settings_import": prefs.restore, "settings_reset": lambda: (prefs.reset(), {"bad": C.hotkeys.reload()})[1],
    "savetext": lambda text, name="text", ext=".txt": (lambda p: (p.write_text(text, "utf-8"), str(p))[1])(outpath("Files", name, ext)),
}


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    log_message = lambda *a: None

    def send(self, body, ct="application/json", code=200, **h):
        body = body if isinstance(body, bytes) else body.encode(); self.send_response(code); self.send_header("Content-Type", ct); self.send_header("Content-Length", str(len(body))); self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in h.items(): self.send_header(k.replace("_", "-"), v)
        self.end_headers(); self.wfile.write(body)

    def ok_host(self):  # blocks DNS rebinding and other sites' scripts
        o = self.headers.get("Origin"); good = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        return self.headers.get("Host") in good and (not o or o.split("//")[-1] in good)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query))
        if not self.ok_host(): return self.send("no", code=403)
        keyed = secrets.compare_digest(q.get("k", "").encode(), KEY.encode())
        try:
            if u.path == "/":
                if not keyed: return self.send("Open Tanto from its own window.", "text/plain", 403)
                return self.send((UI / "index.html").read_text("utf-8").replace('data-theme="dark"', f'data-theme="{"dark" if prefs.dark() else "light"}"'), "text/html; charset=utf-8", Cache_Control="no-store", Content_Security_Policy="default-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:; frame-src 'self' blob: data:; object-src 'none'")
            if u.path == "/file" and keyed: return self.file(Path(q["path"]))
            f = (UI / u.path.lstrip("/")).resolve()
            if UI.resolve() in f.parents and f.is_file(): return self.send(f.read_bytes(), (mimetypes.guess_type(f.name)[0] or "application/octet-stream") + "; charset=utf-8", Cache_Control="no-store")
            self.send("Not found", "text/plain", 404)
        except (ConnectionError, OSError): pass

    def file(self, p):
        if not p.is_file(): return self.send("Not found", "text/plain", 404)
        n = p.stat().st_size; a, b, code = 0, n - 1, 200; r = self.headers.get("Range")
        if r and r.startswith("bytes=") and n:
            x, _, y = r[6:].split(",")[0].partition("-")
            if x: a, b = int(x), min(int(y or n - 1), n - 1)
            else: a = max(0, n - int(y))
            if a > b: return self.send("", code=416, Content_Range=f"bytes */{n}")
            code = 206
        ct = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        if ct in ("text/html", "image/svg+xml", "application/xhtml+xml", "text/xml", "application/xml"): ct = "text/plain" if ct != "image/svg+xml" else ct
        self.send_response(code); self.send_header("Content-Type", {".mkv": "video/webm", ".mov": "video/mp4"}.get(p.suffix.lower(), ct)); self.send_header("Content-Length", str(b - a + 1)); self.send_header("Accept-Ranges", "bytes"); self.send_header("Content-Security-Policy", "sandbox; default-src 'none'; style-src 'unsafe-inline'")
        if code == 206: self.send_header("Content-Range", f"bytes {a}-{b}/{n}")
        self.end_headers()
        with open(p, "rb") as f:
            f.seek(a); left = b - a + 1
            while left > 0 and (d := f.read(min(left, 1 << 18))): self.wfile.write(d); left -= len(d)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not self.ok_host() or not secrets.compare_digest((self.headers.get("X-Key") or "").encode(), KEY.encode()): self.close_connection = True; return self.send("no", code=403)
        u = urllib.parse.urlparse(self.path)
        try:
            if u.path == "/upload":
                nm = Path(dict(urllib.parse.parse_qsl(u.query)).get("n", "file")).name; d = TMP / "in" / secrets.token_hex(4); d.mkdir(parents=True); left = n
                with open(d / nm, "wb") as f:
                    while left > 0 and (b := self.rfile.read(min(left, 1 << 20))): f.write(b); left -= len(b)
                return self.send(json.dumps({"ok": True, "data": fileinfo([d / nm])}))
            a = json.loads(self.rfile.read(n) or b"{}"); name = u.path.rpartition("/")[2]
            if name == "events": s, e = wait_events(int(a.get("since", -1))); return self.send(json.dumps({"seq": s, "events": e}))
            if name == "strip": return self.send(media.strip(a["path"], a.get("n", 24), a.get("high", 88)), "image/jpeg")
            if name == "pdfthumb": return self.send(system.pdf_thumb(a["path"], a["page"], a.get("w", 260)), "image/jpeg")
            if name == "vpreview": return self.send(studio.vpreview(a["path"], a.get("tool"), a.get("opts") or {}, a.get("at")), "image/jpeg")
            if name == "preview": return self.send(images.preview(a["path"], a["op"], a.get("opts") or {}), "image/png")
            fn = API.get(name)
            if not fn: raise UserError("Unknown request.")
            r = json.dumps({"ok": True, "data": fn(**a)}, default=str)
        except UserError as e: r = json.dumps({"ok": False, "error": str(e)})
        except ConnectionError: return
        except Exception as e: traceback.print_exc(); r = json.dumps({"ok": False, "error": f"Something broke: {type(e).__name__}: {e}"})
        try: self.send(r)
        except OSError: pass


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True; allow_reuse_address = False
    def handle_error(self, *a): pass


def serve(port=0):
    s = Server(("127.0.0.1", port), Handler); threading.Thread(target=s.serve_forever, daemon=True).start(); return s, f"http://127.0.0.1:{s.server_port}/?k={KEY}"


def boot_hotkeys():
    def rec(): C.recorder.stop() if C.recorder.on else C.recorder.start({**settings["store"].get("record", {}), "kind": "screen"})
    def show():
        if window: window.show(); window.restore(); C.u32.SetForegroundWindow(__import__("ctypes").wintypes.HWND(window.native.Handle.ToInt64()))
        emit("focus")
    C.hotkeys.extra = auto.sound_keys; C.hotkeys.start({"clip": lambda: C.clips.save(), "record": rec, "shot": lambda: shot("region"), "ocr": lambda: scr_ocr(), "click": lambda: C.clicker.toggle(), "open": show}); return show


def weblink(url):
    """Opens a page in the browser; only Tanto's own project pages."""
    if not url.startswith(f"https://github.com/{update.REPO}"): raise UserError("That link isn't allowed.")
    __import__("webbrowser").open(url); return True


def cleanup():
    for f in (auto.retire, auto.sound_stop, C.clicker.stop, lambda: C.recorder.stop() if C.recorder.on else 0, lambda: C.clips.stop() if C.clips.want else 0, C.lapse_stop, lambda: system.awake(False), lambda: system.gamma(reset=True) if system._gamma0 else 0, lambda: [net.phone.stop(m) for m in list(net.phone.srv)]):
        try: f()
        except Exception: pass
    for j in list(jobs.values()):
        if j.tool in ("record", "scrgif", "lapse"):  # let recordings finish writing
            t = time.time()
            while j.status == "running" and time.time() - t < 60: time.sleep(.1)
        elif j.status == "running": j.cancel()


def sweep():
    """Clear working files left by earlier runs."""
    import shutil
    for d in TMP.iterdir():
        try:
            if d.stat().st_mtime < time.time() - 86400: shutil.rmtree(d, True) if d.is_dir() else d.unlink()
        except OSError: pass


if __name__ == "__main__":  # development server
    if os.environ.get("TANTO_QUIET"): __import__("psutil").Process().nice(64)
    __import__("ctypes").windll.shcore.SetProcessDpiAwareness(2)
    s, url = serve(int(os.environ.get("PORT", 8765))); os.environ.get("TANTO_QUIET") or boot_hotkeys(); auto.start(); print("Tanto dev server up", flush=True)
    while True: time.sleep(60)
