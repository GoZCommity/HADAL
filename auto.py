"""Recipes, watched folders, opening files from Explorer, the soundboard, the stats overlay and drawing on screen."""
import ctypes, json, math, os, subprocess, sys, threading, time, urllib.request
from ctypes import wintypes as W
from pathlib import Path
import numpy as np, psutil
from PIL import Image, ImageDraw, ImageFilter
import capture as C, core, system
from core import *
from core import FFMPEG, NOWIN

tool_fn = None  # server fills this in: (tool, files, options) -> function(job)


# ================================================================ recipes
class Step(core.Job):
    """One step of a recipe: reports into a slice of the parent's progress bar."""
    def __init__(self, up, a, b, note):
        self.up, self.a, self.b, self.pre = up, a, b, note; super().__init__(up.tool, up.title); self.cancelled = up.cancelled
    def step(self, p=None, note=None): self.up.step(None if p is None else self.a + (self.b - self.a) * max(0, min(1, p)), self.pre)
    @property
    def proc(self): return self.up.proc
    @proc.setter
    def proc(self, p): self.up.proc = p


def cook(job, files, steps, name):
    """Runs every file through the steps. Middle results are thrown away; one bad file doesn't stop the rest."""
    if not steps: raise UserError("This recipe has no steps yet.")
    out, failed, n = [], [], len(files) * len(steps); core.making.on = True
    try:
        for i, f in enumerate(files):
            cur, made, keep = [str(f)], [], []
            try:
                for k, st in enumerate(steps):
                    if any(os.path.isdir(c) for c in cur): raise UserError("That step makes a folder, so it has to be the last one.")
                    s = Step(job, (i * len(steps) + k) / n, (i * len(steps) + k + 1) / n, f"{Path(f).name}: step {k + 1} of {len(steps)}")
                    try: r = tool_fn(st["tool"], cur, st.get("opts") or {})(s)
                    finally:
                        if s._tmp: shutil.rmtree(s._tmp, True)
                    if isinstance(r, dict) or not r: raise UserError(f"“{st.get('name') or st['tool']}” can't be used in a recipe.")
                    cur = [str(x) for x in r]; made += cur
                keep = cur
                if len(cur) == 1 and len(steps) > 1 and os.path.isfile(cur[0]):
                    p = Path(cur[0]); q = outpath(p.parent.name, f"{Path(f).stem} - {name}", p.suffix); os.replace(p, q); keep = [str(q)]
                out += keep
            except UserError as e:
                if job.cancelled.is_set(): raise
                failed.append(f"{Path(f).name}: {e}")
            finally:
                for x in made:  # only files this recipe created
                    if x not in keep and x != str(f):
                        try: shutil.rmtree(x, True) if os.path.isdir(x) else os.unlink(x)
                        except OSError: pass
    finally: core.making.on = False
    if not out: raise UserError(failed[0] if failed else "Nothing was made.")
    job.data = {"failed": failed} if failed else None
    return out


def recipe_run(files, steps, name="Recipe"):
    files = [str(f) for f in files or []]
    if not files: raise UserError("Add a file first.")
    for f in files:
        if not os.path.isfile(f): raise UserError(f"File not found: {Path(f).name}")
    return start_job("recipe", name, lambda j: cook(j, files, steps, name))


# ================================================================ watched folders
_w, _wlock = {}, threading.Lock()  # id -> what has been seen and done

def _free(p):
    """True once no other program has the file open, so half-finished downloads and recordings are left alone."""
    k = ctypes.windll.kernel32; k.CreateFileW.restype = ctypes.c_void_p; h = k.CreateFileW(str(p), 0x80000000, 0, None, 3, 0, None)
    if h in (None, ctypes.c_void_p(-1).value): return False
    k.CloseHandle(ctypes.c_void_p(h)); return True

def _list(w):
    ext = set(w.get("ext") or []); r = {}
    with os.scandir(w["dir"]) as it:
        for e in it:
            if e.is_file() and not e.name.startswith((".", "~")) and (not ext or e.name.rpartition(".")[2].lower() in ext): s = e.stat(); r[e.path] = (s.st_size, s.st_mtime_ns)
    return r

def watch_tick():
    with _wlock:
        rec = {r["id"]: r for r in settings["recipes"]}; live = {w["id"] for w in settings["watch"] if w.get("on")}
        for i in set(_w) - live: _w.pop(i)
        for w in settings["watch"]:
            if not w.get("on"): continue
            st = _w.get(w["id"]); r = rec.get(w["recipe"])
            try: now = _list(w)
            except OSError: st = _w.setdefault(w["id"], {"seen": None, "wait": {}, "n": 0}); st["err"] = "That folder isn't there any more."; continue
            if st is None or st["seen"] is None: _w[w["id"]] = {"seen": set(now), "wait": {}, "n": 0, "last": None, "err": None}; continue
            st["err"] = None if r else "Its recipe was deleted."; st["seen"] &= set(now)
            if not r: continue
            for p, sig in now.items():
                if p in st["seen"]: continue
                if p in core.made: st["seen"].add(p); continue
                if sig[0] and st["wait"].get(p) == sig and _free(p):
                    st["seen"].add(p); st["wait"].pop(p, None); st["n"] += 1; st["last"] = Path(p).name
                    recipe_run([p], r["steps"], r["name"]); C.toast(f"{r['name']}: {Path(p).name}")
                else: st["wait"][p] = sig

def watches(): return {i: {k: s.get(k) for k in ("n", "last", "err")} for i, s in list(_w.items())}
def start():
    def loop():
        while True:
            try: watch_tick()
            except Exception: traceback.print_exc()
            time.sleep(2)
    threading.Thread(target=loop, daemon=True).start()


# ================================================================ files from Explorer
_inst = TMP / "running.json"; _open = {"files": [], "t": None}; _ol = threading.Lock()

def announce(port, key): _inst.write_text(json.dumps({"port": port, "key": key, "pid": os.getpid()}), "utf-8")
def retire():
    try: json.loads(_inst.read_text("utf-8"))["pid"] == os.getpid() and _inst.unlink()
    except (OSError, ValueError): pass
def hand_over(files):
    """Called by a second copy of the app: gives its files to the one already running."""
    try:
        j = json.loads(_inst.read_text("utf-8")); u = f"http://127.0.0.1:{int(j['port'])}"
        urllib.request.urlopen(urllib.request.Request(u + "/api/opened", json.dumps({"paths": files}).encode(), {"X-Key": j["key"], "Content-Type": "application/json"}), timeout=5).read(); return True
    except (OSError, ValueError, KeyError): return False
def opened(paths):
    """Explorer starts one copy per selected file, so wait a moment and collect them all."""
    with _ol:
        _open["files"] += [p for p in paths if os.path.exists(p) and p not in _open["files"]]
        if _open["t"]: _open["t"].cancel()
        def go():
            with _ol: f, _open["files"] = _open["files"], []
            if f: emit("opened", paths=f)
        _open["t"] = threading.Timer(.5, go); _open["t"].daemon = True; _open["t"].start()
    return True

MENU = r"Software\Classes\*\shell\Bluejay"
def menu(on=None):
    import winreg as R
    if on is not None:
        if not getattr(sys, "frozen", False): raise UserError("This works once Bluejay is installed.")
        if on:
            with R.CreateKey(R.HKEY_CURRENT_USER, MENU) as k: R.SetValueEx(k, None, 0, R.REG_SZ, "Open in Bluejay"); R.SetValueEx(k, "Icon", 0, R.REG_SZ, sys.executable)
            with R.CreateKey(R.HKEY_CURRENT_USER, MENU + r"\command") as k: R.SetValueEx(k, None, 0, R.REG_SZ, f'"{sys.executable}" "%1"')
        else:
            for s in (MENU + r"\command", MENU):
                try: R.DeleteKey(R.HKEY_CURRENT_USER, s)
                except FileNotFoundError: pass
    try:
        with R.OpenKey(R.HKEY_CURRENT_USER, MENU + r"\command") as k: return sys.executable.lower() in R.QueryValueEx(k, None)[0].lower()
    except FileNotFoundError: return False


# ================================================================ soundboard
_play, _pl = {}, threading.Lock()

def outputs():
    import pyaudiowpatch as pw
    pa = pw.PyAudio()
    try:
        api = pa.get_host_api_info_by_type(pw.paWASAPI); r = []
        for i in range(pa.get_device_count()):
            d = pa.get_device_info_by_index(i)
            if d["hostApi"] == api["index"] and d["maxOutputChannels"] > 0: r.append({"name": d["name"], "default": i == api["defaultOutputDevice"]})
        return r
    finally: pa.terminate()

def sound_play(path, vol=100, out="", also=False, again=False):
    """Plays a file on one output, and on your own speakers too if asked. Playing it again stops it."""
    core.need_ffmpeg()
    if not os.path.isfile(path): raise UserError("That sound has been moved or deleted.")
    with _pl:
        if path in _play:
            _play.pop(path).set()
            if not again: emit("sound", on=list(_play)); return False
        stop = _play[path] = threading.Event()
    import pyaudiowpatch as pw
    def one(dev, first):
        pa = pw.PyAudio(); p = s = None
        try:
            api = pa.get_host_api_info_by_type(pw.paWASAPI); D = [pa.get_device_info_by_index(i) for i in range(pa.get_device_count())]
            d = next((x for x in D if dev and x["name"] == dev and x["hostApi"] == api["index"] and x["maxOutputChannels"]), None) or pa.get_device_info_by_index(api["defaultOutputDevice"])
            rate, ch = int(d["defaultSampleRate"]), max(2, d["maxOutputChannels"]); s = pa.open(format=pw.paInt16, channels=ch, rate=rate, output=True, output_device_index=d["index"], frames_per_buffer=1024)
            p = subprocess.Popen([core.FFMPEG, "-v", "error", "-i", str(path), "-vn", "-f", "s16le", "-ac", "2", "-ar", str(rate), "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NOWIN); g = max(0, min(200, float(vol))) / 100
            while not stop.is_set() and (b := p.stdout.read(4096)):
                a = np.frombuffer(b[:len(b) // 4 * 4], np.int16).reshape(-1, 2)
                if ch > 2: a = np.pad(a, ((0, 0), (0, ch - 2)))
                s.write(np.clip(a * g, -32768, 32767).astype(np.int16).tobytes())
            if not stop.is_set(): time.sleep(s.get_output_latency())
        except Exception as e:
            if first: emit("toast", text=f"That sound couldn't play: {e}")
        finally:
            if p: p.kill()
            try: s and s.close()
            finally: pa.terminate()
        if first:
            with _pl:
                if _play.get(path) is stop: _play.pop(path)
            emit("sound", on=list(_play))
    threading.Thread(target=one, args=(out, True), daemon=True).start()
    if also and out: threading.Thread(target=one, args=("", False), daemon=True).start()
    emit("sound", on=list(_play)); return True

def sound_stop():
    with _pl: [e.set() for e in _play.values()]; _play.clear()
    emit("sound", on=[]); return True
def sound_keys():
    """Global shortcuts for sounds: (keys, action) pairs."""
    o = settings["store"].get("board", {}); return [(s["key"], lambda s=s: sound_play(s["path"], s.get("vol", 100), o.get("out", ""), o.get("also", False), True)) for s in settings["sounds"] if s.get("key")]


# ================================================================ graphics card load
class _Gpu:
    """Reads the same counters as Task Manager, so it works on every brand of card."""
    def __init__(self):
        self.d = ctypes.windll.pdh; self.q, self.c = ctypes.c_void_p(), ctypes.c_void_p()
        self.ok = not self.d.PdhOpenQueryW(None, 0, ctypes.byref(self.q)) and not self.d.PdhAddEnglishCounterW(self.q, r"\GPU Engine(*)\Utilization Percentage", 0, ctypes.byref(self.c)); self.ok and self.d.PdhCollectQueryData(self.q)
    def read(self):
        if not self.ok or self.d.PdhCollectQueryData(self.q): return None
        n, k = W.DWORD(0), W.DWORD(0); self.d.PdhGetFormattedCounterArrayW(self.c, 0x200, ctypes.byref(n), ctypes.byref(k), None)
        if not n.value: return None
        class V(ctypes.Structure): _fields_ = [("name", ctypes.c_wchar_p), ("st", W.DWORD), ("v", ctypes.c_double)]
        b = ctypes.create_string_buffer(n.value)
        if self.d.PdhGetFormattedCounterArrayW(self.c, 0x200, ctypes.byref(n), ctypes.byref(k), b): return None
        g = {}
        for x in ctypes.cast(b, ctypes.POINTER(V))[:k.value]:
            if x.st in (0, 1) and x.name: e = x.name[x.name.find("luid"):]; g[e] = g.get(e, 0) + x.v
        return min(100, max(g.values(), default=0))
    def close(self): self.ok and self.d.PdhCloseQuery(self.q); self.ok = False


# ================================================================ stats overlay
_bar = {"on": None}
def bar_state(): return bool(_bar["on"])
def bar(o):
    old = _bar["on"]; _bar["on"] = None
    if old: old.set()
    if not o.get("on"): emit("rec", state=C.state()); return False
    stop = threading.Event(); _bar["on"] = stop; show = o.get("show") or ["cpu", "gpu", "ram"]; box = {}
    def build():
        import tkinter.font as tf
        t = C.ov.top(C.monitors()[1]["left"], C.monitors()[1]["top"], 1, 1, "#02060f", through=True, hide=not o.get("rec"), alpha=max(.3, min(1, float(o.get("alpha") or 85) / 100))); f = tf.Font(family="Bahnschrift", size=int(o.get("size") or 12)); box.update(t=t, f=f, l=C.ov.tk.Label(t, font=f, fg="white", bg="#02060f", padx=10, pady=5)); box["l"].pack()
    def draw(s):
        t = box.get("t"); ms = C.monitors()[1:]; m = ms[min(int(o.get("screen") or 0), len(ms) - 1)]; box["l"].configure(text=s); t.update_idletasks(); w, h = box["l"].winfo_reqwidth(), box["l"].winfo_reqheight(); c = o.get("corner") or "tl"
        t.geometry(f"{w}x{h}+{m['left'] + (12 if c[1] == 'l' else m['width'] - w - 12)}+{m['top'] + (12 if c[0] == 't' else m['height'] - h - 12)}"); t.update_idletasks(); t.attributes("-topmost", True)
    def run():
        g = _Gpu() if "gpu" in show else None; T = psutil.cpu_times(); N = psutil.net_io_counters(); tm = time.time()
        try:
            C.ov.call(build)
            while not stop.wait(1):
                a = []; now = psutil.cpu_times(); tot = sum(now) - sum(T); idle = now.idle - T.idle
                if "cpu" in show: a.append(f"CPU {max(0, 100 * (1 - idle / tot)) if tot > 0 else 0:.0f}%")
                if g: v = g.read(); a.append("GPU –" if v is None else f"GPU {v:.0f}%")
                if "ram" in show: a.append(f"RAM {psutil.virtual_memory().percent:.0f}%")
                if "net" in show: n = psutil.net_io_counters(); dt = time.time() - tm; a.append(f"↓ {(n.bytes_recv - N.bytes_recv) * 8 / dt / 1e6:.1f}  ↑ {(n.bytes_sent - N.bytes_sent) * 8 / dt / 1e6:.1f} Mb/s"); N = n
                if "time" in show: a.append(time.strftime("%H:%M"))
                T, tm = now, time.time(); box["text"] = "   ".join(a); C.ov.call(lambda: draw(box["text"]))
        except Exception: traceback.print_exc()
        finally:
            if g: g.close()
            if _bar["on"] is stop: _bar["on"] = None
            C.ov.call(lambda: box.get("t") and box["t"].destroy())
    _bar["box"] = box; threading.Thread(target=run, daemon=True).start(); emit("rec", state=C.state()); return True


# ================================================================ draw on screen
INKS = ["#2f6bff", "#ffffff", "#ff3b4e", "#ffd23f", "#27d17c", "#000000"]
def _arrow(a, b, w):
    r = math.atan2(b[1] - a[1], b[0] - a[0]); s = 8 + w * 3; return [b, (b[0] - s * math.cos(r - .45), b[1] - s * math.sin(r - .45)), (b[0] - s * math.cos(r + .45), b[1] - s * math.sin(r + .45))]
def ink(im, ops):
    """Paints the marks onto a full-quality copy of the screenshot."""
    import images; im = im.convert("RGB")
    for o in ops:
        k, p, c, w = o["k"], o["p"], o["c"], o["w"]; d = ImageDraw.Draw(im)
        if k == "hide":
            x0, x1 = sorted((p[0][0], p[-1][0])); y0, y1 = sorted((p[0][1], p[-1][1])); x0, y0, x1, y1 = max(0, x0), max(0, y0), min(im.width, x1), min(im.height, y1)
            if x1 - x0 > 1 and y1 - y0 > 1: q = im.crop((x0, y0, x1, y1)); n = max(10, min(q.size) // 5); im.paste(q.resize((max(1, q.width // n), max(1, q.height // n)), Image.BOX).resize(q.size, Image.NEAREST), (x0, y0))
        elif k == "pen": len(p) > 1 and d.line(p, fill=c, width=w, joint="curve"); [d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=c) for x, y in (p[0], p[-1])]
        elif k == "mark" and len(p) > 1: m = Image.new("L", im.size, 0); ImageDraw.Draw(m).line(p, fill=110, width=w * 5, joint="curve"); im.paste(Image.new("RGB", im.size, c), (0, 0), m)
        elif k == "box": x0, x1 = sorted((p[0][0], p[-1][0])); y0, y1 = sorted((p[0][1], p[-1][1])); d.rectangle((x0, y0, x1, y1), outline=c, width=w)
        elif k == "arrow" and p[0] != p[-1]: d.line([p[0], p[-1]], fill=c, width=w); d.polygon(_arrow(p[0], p[-1], w), fill=c)
        elif k == "num": x, y = p[0]; r = 13 + w * 2; d.ellipse((x - r, y - r, x + r, y + r), fill=c); d.text((x, y), str(o["n"]), fill="#000" if c in ("#ffffff", "#ffd23f", "#27d17c") else "#fff", font=images.font("bold", int(r * 1.15)), anchor="mm")
    return im

def draw(screen=None):
    """Freezes one screen so you can draw on it. Returns {im, how} or None."""
    if C.ov.busy: raise UserError("Already picking.")
    C.ov.busy = True
    try:
        ms = C.monitors()[1:]; pt = W.POINT(); C.u32.GetCursorPos(ctypes.byref(pt)); i = int(screen) if screen is not None else next((k for k, m in enumerate(ms) if m["left"] <= pt.x < m["left"] + m["width"] and m["top"] <= pt.y < m["top"] + m["height"]), 0); m = ms[i]
        im = C.grab(0, {"x": m["left"], "y": m["top"], "w": m["width"], "h": m["height"]}); st = {"k": "pen", "c": INKS[0], "w": 5, "ops": [], "cur": None}; res = {}; ev = threading.Event()
        def build():
            from PIL import ImageTk
            t = C.ov.top(m["left"], m["top"], m["width"], m["height"], hide=False); c = C.ov.tk.Canvas(t, highlightthickness=0, cursor="pencil", bg="black"); c.pack(fill="both", expand=True); bg = c.create_image(0, 0, anchor="nw")
            def paint(): t.im = ImageTk.PhotoImage(ink(im, st["ops"]), master=t); c.itemconfigure(bg, image=t.im)
            def end(how=None): res["r"] = how and {"im": ink(im, st["ops"]), "how": how}; t.destroy(); ev.set()
            def undo(): st["ops"] and st["ops"].pop(); paint()
            B = [("pen", "Pen"), ("mark", "Highlight"), ("arrow", "Arrow"), ("box", "Box"), ("num", "Number"), ("hide", "Hide")]; D = [(undo, "Undo"), (lambda: end("copy"), "Copy"), (lambda: end("save"), "Save"), (end, "Close")]
            def bar_():
                c.delete("bar"); x = max(8, (m["width"] - 1010) // 2); y = 16; c.create_rectangle(x - 8, y - 6, x + 1002, y + 44, fill="#02060f", outline="#1f4bff", tags="bar")
                def b(lb, w, f, on=False):
                    nonlocal x
                    g = f"b{x}"; c.create_rectangle(x, y, x + w, y + 38, fill="#ffffff" if on else "#0a1230", outline="", tags=("bar", g)); c.create_text(x + w // 2, y + 19, text=lb, fill="black" if on else "white", font=("Bahnschrift", 12), tags=("bar", g)); c.tag_bind(g, "<Button-1>", lambda e: (f(), "break")[1]); x += w + 4
                for k, lb in B: b(lb, 78 if k != "mark" else 88, lambda k=k: (st.update(k=k), bar_()), st["k"] == k)
                x += 8
                for q in INKS:
                    g = f"c{q}"; c.create_rectangle(x, y + 5, x + 28, y + 33, fill=q, outline="#ffffff" if st["c"] == q else "#33406b", width=3 if st["c"] == q else 1, tags=("bar", g)); c.tag_bind(g, "<Button-1>", lambda e, q=q: (st.update(c=q), bar_())); x += 34
                x += 8
                for f, lb in D: b(lb, 62, f)
            def live():
                c.delete("live"); o = st["cur"]
                if not o: return
                p, w = o["p"], o["w"]; F = [v for q in p for v in q]
                if o["k"] in ("pen", "mark") and len(p) > 1: c.create_line(*F, fill=o["c"], width=w if o["k"] == "pen" else w * 5, capstyle="round", joinstyle="round", stipple="" if o["k"] == "pen" else "gray50", tags="live")
                elif o["k"] in ("box", "hide"): c.create_rectangle(*p[0], *p[-1], outline=o["c"] if o["k"] == "box" else "#ffffff", width=w if o["k"] == "box" else 2, dash=() if o["k"] == "box" else (4, 4), tags="live")
                elif o["k"] == "arrow" and p[0] != p[-1]: c.create_line(*p[0], *p[-1], fill=o["c"], width=w, tags="live"); c.create_polygon(*[v for q in _arrow(p[0], p[-1], w) for v in q], fill=o["c"], tags="live")
            def down(e):
                if e.y < 62 and abs(e.x - m["width"] // 2) < 520: return
                o = {"k": st["k"], "p": [(e.x, e.y)], "c": st["c"], "w": st["w"]}
                if o["k"] == "num": o["n"] = 1 + sum(q["k"] == "num" for q in st["ops"]); st["ops"].append(o); paint()
                else: st["cur"] = o
            def move(e):
                o = st["cur"]
                if o: o["p"] = o["p"] + [(e.x, e.y)] if o["k"] in ("pen", "mark") else [o["p"][0], (e.x, e.y)]; live()
            def rel(e):
                if st["cur"]: st["ops"].append(st["cur"]); st["cur"] = None; paint(); live()
            def wheel(e): st["w"] = max(2, min(24, st["w"] + (1 if e.delta > 0 else -1)))
            c.bind("<Button-1>", down); c.bind("<B1-Motion>", move); c.bind("<ButtonRelease-1>", rel); c.bind("<MouseWheel>", wheel); c.bind("<Button-3>", lambda e: undo())
            for k, f in (("<Escape>", end), ("<Control-z>", undo), ("<Control-c>", lambda: end("copy")), ("<Control-s>", lambda: end("save")), ("<Return>", lambda: end("copy"))): t.bind(k, lambda e, f=f: f())
            paint(); bar_(); t.focus_force(); t.grab_set(); C.ov.cancel = end; C.ov.dbg = c
        C.ov.call(build)
        if not ev.wait(900): C.ov.call(lambda: C.ov.cancel()); return None
        return res.get("r")
    finally: C.ov.busy = False

def draw_screen(screen=None):
    r = draw(screen)
    if not r: return None
    p = outpath("Screenshots", "Drawing " + stamp(), ".png"); r["im"].save(p)
    if r["how"] == "copy": system.clip_image(r["im"])
    C.toast("Drawing copied" if r["how"] == "copy" else "Drawing saved"); start_job("draw", "Drawing", lambda _: [p]); return {"path": str(p)}
