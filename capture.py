"""Screen, sound, overlays, hotkeys and the clicker."""
import asyncio, ctypes, math, os, queue, random, shutil, subprocess, threading, time
from ctypes import wintypes as W
from pathlib import Path
import mss, numpy as np
from PIL import Image, ImageEnhance
from core import *
from core import NOWIN
import system

u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
RATE = 48000


# ================================================================ sound
class Source:
    """One WASAPI stream laid onto a shared wall-clock timeline, so silence and jitter can't shift it."""
    N = RATE * 8

    def __init__(self, pa, dev):
        import pyaudiowpatch as pw
        self.ring, self.pos, self.t0, self.level = np.zeros((self.N, 2), np.float32), None, None, 0.0
        self.ch, self.rate, self.lock = max(1, dev["maxInputChannels"]), int(dev["defaultSampleRate"]), threading.Lock()
        self.stream = pa.open(format=pw.paInt16, channels=self.ch, rate=self.rate, input=True, input_device_index=dev["index"], frames_per_buffer=self.rate // 100, stream_callback=self.cb)

    def cb(self, data, n, *_):
        a = np.frombuffer(data, np.int16).reshape(-1, self.ch).astype(np.float32) / 32768
        a = np.repeat(a, 2, 1) if self.ch == 1 else a[:, :2]
        self.level = max(self.level * .85, float(np.abs(a).max(initial=0)))
        if self.t0 is not None and len(a):
            if self.rate != RATE:
                m = round(len(a) * RATE / self.rate); x = np.arange(m) * len(a) / m; a = np.stack([np.interp(x, np.arange(len(a)), a[:, c]) for c in (0, 1)], 1).astype(np.float32)
            want = int((time.perf_counter() - self.t0) * RATE) - len(a)
            with self.lock:
                if self.pos is None or abs(want - self.pos) > RATE * .06: self.pos = want
                i = np.arange(self.pos, self.pos + len(a)); ok = i >= 0; self.ring[i[ok] % self.N] = a[ok]; self.pos += len(a)
        return None, 0

    def take(self, a, b):
        i = np.arange(a, b) % self.N
        with self.lock: r = self.ring[i].copy(); self.ring[i] = 0
        return r


class Feeder:
    """Mixes PC sound and/or mic and writes a gapless PCM stream into an ffmpeg stdin."""
    def __init__(self, pc=True, mic=False, pc_vol=1, mic_vol=1):
        import pyaudiowpatch as pw
        self.pa, self.src, self.stop = pw.PyAudio(), [], threading.Event(); self.warn = []; self.closed = threading.Event()
        for want, f, v, n in ((pc, self.pa.get_default_wasapi_loopback, pc_vol, "PC sound"), (mic, lambda: self.pa.get_device_info_by_index(self.pa.get_host_api_info_by_type(pw.paWASAPI)["defaultInputDevice"]), mic_vol, "microphone")):
            if want:
                try: self.src.append((Source(self.pa, f()), v))
                except Exception: self.warn.append(n)

    @property
    def level(self): return max([s.level for s, _ in self.src] or [0])

    def run(self, pipe):
        done = pre = int(RATE * .04); self.secs = .1
        try:
            pipe.write(b"\0" * pre * 4); pipe.flush(); t0 = time.perf_counter() - pre / RATE
            for s, _ in self.src: s.t0 = t0
            while True:
                end = self.stop.is_set(); to = int((time.perf_counter() - t0 - (.02 if end else .15)) * RATE)
                if to > done:
                    m = np.zeros((to - done, 2), np.float32)
                    for s, v in self.src: m += s.take(done, to) * v
                    pipe.write((np.clip(m, -1, 1) * 32767).astype(np.int16).tobytes()); pipe.flush(); done = to
                self.secs = done / RATE
                if end: break
                time.sleep(.02)
        except (OSError, ValueError): pass
        finally:
            try: pipe.close()
            except OSError: pass
            self.closed.set(); self.close()

    def close(self):
        for s, _ in self.src:
            try: s.stream.stop_stream(); s.stream.close()
            except Exception: pass
        self.src = []
        try: self.pa.terminate()
        except Exception: pass


PCM = ["-probesize", "32", "-analyzeduration", "0", "-f", "s16le", "-ar", str(RATE), "-ac", "2", "-i", "pipe:0"]


def monitors():
    with mss.MSS() as m: return [dict(x) for x in m.monitors]


def screen_input(o):
    """-i arguments for the chosen source: whole screen, region or window."""
    fps = int(o.get("fps") or 60); cur = int(o.get("cursor", True))
    if o.get("hwnd"):
        if not u32.IsWindow(W.HWND(int(o["hwnd"]))): raise UserError("That window has been closed. Pick another one.")
        if u32.IsIconic(W.HWND(int(o["hwnd"]))): raise UserError("That window is minimised. Open it first, then record.")
        g = f"gfxcapture=hwnd={int(o['hwnd'])}:max_framerate={fps}:capture_cursor={cur}"
    else:
        g = f"ddagrab=framerate={fps}:draw_mouse={cur}"; ms = monitors(); i = int(o.get("screen") or 0); r = o.get("region")
        if r:
            i = next((k for k, m in enumerate(ms[1:]) if m["left"] <= r["x"] < m["left"] + m["width"] and m["top"] <= r["y"] < m["top"] + m["height"]), 0); m = ms[i + 1]
            w, h = min(r["w"], m["left"] + m["width"] - r["x"]) // 2 * 2, min(r["h"], m["top"] + m["height"] - r["y"]) // 2 * 2
            if w < 32 or h < 32: raise UserError("That area is too small to record.")
            g += f":offset_x={r['x']-m['left']}:offset_y={r['y']-m['top']}:video_size={w}x{h}"
        g += f":output_idx={i}"
    return ["-f", "lavfi", "-i", g + ",hwdownload,format=bgra"]


def encode_args(fps):
    e = hw_encoder()
    return ["-c:v", e, *{"h264_amf": ["-quality", "speed", "-rc", "cqp", "-qp_i", "21", "-qp_p", "23"], "h264_nvenc": ["-preset", "p4", "-rc", "vbr", "-cq", "23", "-b:v", "0"], "h264_qsv": ["-global_quality", "23"], "libx264": ["-preset", "ultrafast", "-crf", "22"]}[e], "-g", str(fps * 2)]


class Recorder:
    def __init__(self): self.p = self.feed = None; self.t0 = 0; self.meta = {}; self.lock = threading.RLock()

    @property
    def on(self): return bool(self.p and self.p.poll() is None)

    def _spawn(self, args, feed):
        self.log = open(TMP / f"ff-{id(self)}.log", "wb"); self.feed = feed
        self.p = subprocess.Popen([FFMPEG, "-hide_banner", "-y", "-loglevel", "error", *map(str, args)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self.log, creationflags=NOWIN | (0 if os.environ.get("TANTO_QUIET") else 0x8000))
        self.th = threading.Thread(target=feed.run, args=(self.p.stdin,), daemon=True); self.th.start(); self.t0 = time.time()

    def _err(self):
        try: self.log.close(); return (TMP / f"ff-{id(self)}.log").read_text("utf-8", "replace").strip().splitlines()[-1][:240]
        except (OSError, IndexError): return "it stopped on its own"

    def start(self, o):
        with self.lock:
            need_ffmpeg()
            if self.on: raise UserError("Already recording.")
            k = o.get("kind", "screen"); self.meta = {**o, "kind": k}
            if k == "audio":
                fm = o.get("format") or "mp3"; f = Feeder(o.get("pc", False), o.get("mic", True))
                if not f.src: f.close(); raise UserError("No " + " or ".join(f.warn or ["sound source"]) + " available. Check Windows sound settings.")
                self.file = outpath("Recordings", ("Voice " if o.get("mic", True) and not o.get("pc") else "Sound ") + stamp(), "." + fm)
                from media import ACODEC
                self._spawn([*PCM, *ACODEC[fm], self.file], f)
            else:
                fps = int(o.get("fps") or 60); inp = screen_input(o); enc = encode_args(fps); f = Feeder(o.get("pc", True), o.get("mic", False)); self.file = TMP / f"rec-{int(time.time())}.mkv"
                sc = ["-vf", f"scale=-2:'min({int(o['height'])},ih)',format=nv12"] if o.get("height") else ["-vf", "crop=trunc(iw/2)*2:trunc(ih/2)*2,format=nv12"]
                self._spawn([*inp, *PCM, "-map", "0:v", "-map", "1:a", *sc, "-r", fps, *enc, "-c:a", "aac", "-b:a", "192k", "-max_interleave_delta", "1", "-cluster_time_limit", "500", "-flush_packets", "1", self.file], f)
                time.sleep(.9)
                if not self.on: f.stop.set(); raise UserError("Recording couldn't start: " + self._err())
            if self.meta.get("max"): threading.Thread(target=self._limit, args=(self.p, float(self.meta["max"])), daemon=True).start()
            emit("rec", state=state()); toast("Recording")
            return True

    def _limit(self, p, s):
        end = time.time() + s
        while time.time() < end and p.poll() is None: time.sleep(.1)
        if self.p is p and p.poll() is None: self.stop()

    def stop(self):
        with self.lock:
            if not self.p: raise UserError("Nothing is recording.")
            p, self.feed_done = self.p, self.feed.stop.set()
            if self.meta["kind"] != "audio":  # the picture never ends by itself and -shortest can deadlock, so end it once the last sound is written
                self.feed.closed.wait(3); time.sleep(.7); p.poll() is None and p.terminate()
            try: p.wait(12)
            except subprocess.TimeoutExpired: p.kill(); p.wait()
            self.p = None; f, m, secs_ = self.file, self.meta, self.feed.secs; emit("rec", state=state())
            if not f.exists() or f.stat().st_size < 1000: raise UserError("Nothing was recorded: " + self._err())
        if m["kind"] == "audio": out = f; toast("Saved " + out.name); j = start_job("voice", "Recording saved", lambda job: [out])
        else:
            gif = m["kind"] == "gif"
            def fin(job):
                d, pad = secs_, 0
                if m.get("hwnd"):
                    end = {"video": 0, "audio": 0}
                    for l in subprocess.run([FFPROBE, "-v", "error", "-show_entries", "packet=codec_type,pts_time", "-of", "csv=p=0", str(f)], capture_output=True, text=True, creationflags=NOWIN).stdout.split():
                        k, t = (l.split(",") + [""])[:2]
                        if k in end and t[:1].isdigit(): end[k] = max(end[k], float(t))
                    pad = max(0, end["audio"] - end["video"])
                if gif:
                    out = outpath("Recordings", "Screen " + stamp(), ".gif"); w = int(m.get("width") or 640); fps = int(m.get("gfps") or 15)
                    ff(job, ["-i", f, "-filter_complex", f"[0:v]fps={fps},scale='min({w},iw)':-2:flags=lanczos,split[x][y];[x]palettegen=stats_mode=diff[p];[y][p]paletteuse=dither=sierra2_4a", "-loop", 0, out], d)
                else: out = outpath("Recordings", "Recording " + stamp(), ".mp4"); ff(job, ["-i", f, *(["-map", "0:v", "-map", "0:a", "-vf", f"tpad=stop_mode=clone:stop_duration={pad:.3f},format=nv12", *encode_args(int(m.get("fps") or 60)), "-c:a", "copy"] if pad > .15 else ["-map", "0", "-c", "copy"]), "-t", f"{d:.3f}", "-movflags", "+faststart", out], d)
                f.unlink(missing_ok=True); toast("Saved " + out.name); return [out]
            j = start_job("scrgif" if gif else "record", "Screen GIF" if gif else "Recording", fin)
        return j.id


class ClipBuffer:
    """Keeps the last few minutes as two-second segments on disk. Saving joins them without re-encoding."""
    SEG = 2

    def __init__(self): self.want = False; self.rec = None; self.o = {}; self.err = None; self.lock = threading.RLock()

    @property
    def on(self): return bool(self.rec and self.rec.on)

    def start(self, o):
        with self.lock:
            if self.want: return True
            need_ffmpeg(); self.o, self.want, self.err = dict(o), True, None; self.dir = TMP / f"clip-{os.getpid()}"; shutil.rmtree(self.dir, True); self.dir.mkdir(parents=True)
            self.n = 0
            try: self._go()
            except Exception: self.want = False; raise
            threading.Thread(target=self._keep, daemon=True).start(); emit("rec", state=state()); return True

    def _go(self):
        fps = int(self.o.get("fps") or 60); r = Recorder(); f = Feeder(self.o.get("pc", True), self.o.get("mic", False)); self.run_id = self.n = getattr(self, "n", 0) + 1; self.t_run = time.time()
        r._spawn([*screen_input({**self.o, "fps": fps}), *PCM, "-map", "0:v", "-map", "1:a", "-vf", (f"scale=-2:'min({int(self.o['height'])},ih)'," if self.o.get("height") else "crop=trunc(iw/2)*2:trunc(ih/2)*2,") + "format=nv12", "-r", fps, *encode_args(fps), "-force_key_frames", f"expr:gte(t,n_forced*{self.SEG})",
                  "-c:a", "aac", "-b:a", "192k", "-f", "segment", "-segment_time", self.SEG, "-segment_format", "mpegts", self.dir / f"r{self.n:03d}-%06d.ts"], f)
        self.rec = r; time.sleep(.9)
        if not r.on: f.stop.set(); self.err = r._err(); raise UserError("The clip buffer couldn't start: " + self.err)

    def _segs(self): return sorted(self.dir.glob(f"r{self.run_id:03d}-*.ts"))

    def _keep(self):
        fails = 0
        while self.want:
            time.sleep(1)
            if not self.want: break
            if not self.on:  # display mode changes and fullscreen switches end a capture: pick it back up
                fails += 1
                if fails > 20: self.want = False; self.err = "Screen capture kept stopping."; emit("toast", text="Clip buffer stopped"); emit("rec", state=state()); break
                time.sleep(min(5, fails))
                with self.lock:
                    if self.want:
                        try: self._go()
                        except Exception: pass
                continue
            if time.time() - self.t_run > 30: fails = 0
            keep = int(self.o.get("seconds") or 30) // self.SEG + 4; cut = time.time() - (keep + 2) * self.SEG
            for s in self._segs()[:-keep]: self._rm(s)
            for s in self.dir.glob("r*.ts"):
                try: (s.stat().st_mtime < cut) and self._rm(s)
                except OSError: pass

    @staticmethod
    def _rm(p):
        try: p.unlink()
        except OSError: pass

    def save(self, seconds=None):
        if not self.on: raise UserError("Turn the clip buffer on first.")
        s = int(seconds or self.o.get("seconds") or 30); toast(f"Clipping last {s} seconds")
        def go(job):
            segs = self._segs()
            if not segs: raise UserError("The buffer has only just started. Give it a few seconds.")
            cur = segs[-1]; job.step(.1, "Finishing the last moment"); t = time.time()
            while self.on and time.time() - t < 6 and self._segs()[-1] == cur: time.sleep(.05)
            take = [x for x in self._segs() if x <= cur and x.stat().st_size > 0][-math.ceil(s / self.SEG):]
            for k, x in enumerate(take): shutil.copy(x, job.tmp / f"{k:04d}.ts")
            out = outpath("Clips", "Clip " + stamp(), ".mp4"); ff(job, ["-fflags", "+genpts", "-i", "concat:" + "|".join(f"{k:04d}.ts" for k in range(len(take))), "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", "-bsf:a", "aac_adtstoasc", "-movflags", "+faststart", out], len(take) * self.SEG, .3, 1)
            toast("Clip saved"); return [out]
        return start_job("clips", f"Clip, last {s} s", go).id

    def stop(self):
        with self.lock:
            self.want = False
            if self.rec and self.rec.p:
                self.rec.feed.stop.set(); self.rec.p.terminate()
                try: self.rec.p.wait(6)
                except subprocess.TimeoutExpired: self.rec.p.kill()
            self.rec = None; time.sleep(.1)
            if hasattr(self, "dir"): shutil.rmtree(self.dir, True)
        emit("rec", state=state()); return True


recorder, clips = Recorder(), ClipBuffer()


# ================================================================ timelapse
_lapse = {"on": False, "n": 0}
def lapse_start(o):
    """Encodes while it records, so an all-day timelapse needs next to no disk space and only the finished video is left."""
    if _lapse["on"]: raise UserError("A timelapse is already running.")
    need_ffmpeg(); gap = max(.2, float(o.get("every") or 2)); fps = int(o.get("fps") or 30); part = TMP / f"lapse-{time.time_ns()}.mkv"; _lapse.update(on=True, n=0, t0=time.time())
    def snap(m):
        """One frame, or None while Windows hides the screen (locked, asleep or asking for permission)."""
        try: g = m.grab(m.monitors[min(int(o.get("screen") or 0) + 1, len(m.monitors) - 1)]); return Image.frombytes("RGB", g.size, g.bgra, "raw", "BGRX")
        except Exception: return None
    def run():
        p = size = None
        try:
            with mss.MSS() as m:
                while _lapse["on"]:
                    t = time.time(); im = snap(m)
                    if im:
                        if not p:
                            from media import X264
                            size = im.size; p = subprocess.Popen([FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}", "-framerate", str(fps), "-i", "pipe:0", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", *X264[:-2], str(part)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN | 0x4000)
                        p.stdin.write((im if im.size == size else im.resize(size)).tobytes()); _lapse["n"] += 1
                    while _lapse["on"] and time.time() - t < gap: time.sleep(.05)
        except OSError: pass  # the encoder stopped, for example on a full disk: keep what it managed to write
        finally: _lapse["on"] = False
        n = _lapse["n"]
        def fin(job):
            job.step(.1, "Finishing the video")
            if p:
                try: p.stdin.close()
                except OSError: pass
                p.wait(120)
            if not n or not part.exists(): raise UserError("The screen was hidden the whole time, so there's nothing to save.")
            out = outpath("Recordings", "Timelapse " + stamp(), ".mp4"); ff(job, ["-i", part, "-c", "copy", "-movflags", "+faststart", out], n / fps); part.unlink(missing_ok=True); return [out]
        start_job("lapse", "Timelapse", fin); emit("rec", state=state())
    threading.Thread(target=run, daemon=True).start(); emit("rec", state=state()); return True
def lapse_stop(): _lapse["on"] = False; return True


# ================================================================ overlays (one Tk thread owns every overlay window)
class Overlay:
    def __init__(self): self.q = queue.Queue(); self.ready = threading.Event(); self.cross = None; self.pins = []; self.busy = False; self.th = None

    def _boot(self):
        import tkinter as tk
        self.tk = tk; self.root = tk.Tk(); self.root.withdraw(); self.ready.set()
        def poll():
            try:
                while True:
                    fn, box, ev = self.q.get_nowait()
                    try: box["r"] = fn()
                    except Exception as e: box["e"] = e
                    ev.set()
            except queue.Empty: pass
            self.root.after(20, poll)
        poll(); self.root.mainloop()

    def call(self, fn, wait=True):
        if not self.th: self.th = threading.Thread(target=self._boot, daemon=True); self.th.start()
        if not self.ready.wait(8): raise UserError("Overlays aren't available.")
        box, ev = {}, threading.Event(); self.q.put((fn, box, ev))
        if wait:
            ev.wait(10)
            if "e" in box: raise box["e"]
            return box.get("r")

    def top(self, x, y, w, h, bg="#000001", clear=False, through=False, hide=True, alpha=None):
        t = self.tk.Toplevel(self.root); t.overrideredirect(True); t.geometry(f"{w}x{h}+{x}+{y}"); t.configure(bg=bg); t.attributes("-topmost", True)
        if clear: t.attributes("-transparentcolor", bg)
        if alpha: t.attributes("-alpha", alpha)  # before the styles below, which Tk would reset
        t.update_idletasks(); hw = W.HWND(u32.GetParent(t.winfo_id()))
        if through: u32.SetWindowLongW(hw, -20, u32.GetWindowLongW(hw, -20) | 0x80000 | 0x20 | 0x08000000 | 0x80)
        if hide: u32.SetWindowDisplayAffinity(hw, 0x11)
        return t

ov = Overlay()


def toast(text):
    emit("toast", text=text)
    if not settings.get("toasts") or os.environ.get("TANTO_QUIET"): return
    def f():
        import tkinter.font as tf
        fo = tf.Font(family="Bahnschrift", size=13); w = fo.measure(text) + 52; m = monitors()[1]; t = ov.top(m["left"] + m["width"] - w - 24, m["top"] + 24, w, 44, "#02060f", through=True)
        ov.tk.Frame(t, bg="#1f4bff", width=6).pack(side="left", fill="y"); ov.tk.Label(t, text=text, font=fo, fg="white", bg="#02060f").pack(side="left", padx=18); t.after(1900, t.destroy)
    try: ov.call(f, wait=False)
    except Exception: pass


def grab(mon=0, region=None):
    with mss.MSS() as m:
        g = m.grab({"left": region["x"], "top": region["y"], "width": region["w"], "height": region["h"]} if region else m.monitors[mon]); return Image.frombytes("RGB", g.size, g.bgra, "raw", "BGRX")


def pick(mode="region"):
    """Freeze the desktop, let the user drag a box or pick a pixel. Returns (rect or colour, image) or None."""
    if ov.busy: raise UserError("Already picking.")
    ov.busy = True
    try:
        v = monitors()[0]; im = grab(0); res = {}; ev = threading.Event(); hint = {"region": "Drag to select. Esc cancels.", "ruler": "Drag to measure. Esc cancels.", "color": "Click a pixel. Esc cancels."}[mode]
        def build():
            from PIL import ImageTk
            t = ov.top(v["left"], v["top"], v["width"], v["height"], hide=False); c = ov.tk.Canvas(t, highlightthickness=0, cursor="crosshair", bg="black"); c.pack(fill="both", expand=True)
            base = im if mode == "color" else ImageEnhance.Brightness(im).enhance(.45); t.im = ImageTk.PhotoImage(base, master=t); c.create_image(0, 0, image=t.im, anchor="nw"); st = {}
            c.create_rectangle(v["width"] // 2 - 160, 24, v["width"] // 2 + 160, 62, fill="#02060f", outline=""); c.create_text(v["width"] // 2, 43, text=hint, fill="white", font=("Bahnschrift", 13))
            def end(r=None): res["r"] = r; t.destroy(); ev.set()
            def label(x, y, s):
                c.delete("lb"); x, y = min(x, v["width"] - 150), min(y, v["height"] - 40); c.create_rectangle(x, y, x + 12 + 9 * len(s), y + 26, fill="#1f4bff", outline="", tags="lb"); c.create_text(x + 8, y + 13, text=s, fill="white", anchor="w", font=("Bahnschrift", 12), tags="lb")
            def draw(e):
                if "a" not in st: return
                x0, y0 = min(st["a"][0], e.x), min(st["a"][1], e.y); x1, y1 = max(st["a"][0], e.x), max(st["a"][1], e.y); c.delete("sel")
                if x1 - x0 > 1 and y1 - y0 > 1: t.cr = ImageTk.PhotoImage(im.crop((x0, y0, x1, y1)), master=t); c.create_image(x0, y0, image=t.cr, anchor="nw", tags="sel")
                c.create_rectangle(x0, y0, x1, y1, outline="#5b8cff", width=2, tags="sel"); s = f"{x1-x0} × {y1-y0}" + (f"  {math.hypot(x1-x0, y1-y0):.0f}" if mode == "ruler" else ""); label(x1 + 8, y1 + 8, s); st["r"] = {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}
            def loupe(e):
                x, y = max(0, min(e.x, im.width - 1)), max(0, min(e.y, im.height - 1)); st["c"] = "#%02x%02x%02x" % im.getpixel((x, y)); z = im.crop((x - 7, y - 7, x + 8, y + 8)).resize((150, 150), Image.NEAREST); t.z = ImageTk.PhotoImage(z, master=t); c.delete("sel")
                X, Y = (x + 24 if x < v["width"] - 200 else x - 174), (y + 24 if y < v["height"] - 220 else y - 200); c.create_image(X, Y, image=t.z, anchor="nw", tags="sel"); c.create_rectangle(X, Y, X + 150, Y + 150, outline="white", width=2, tags="sel"); c.create_rectangle(X + 70, Y + 70, X + 80, Y + 80, outline="#1f4bff", width=2, tags="sel"); label(X, Y + 154, st["c"])
            if mode == "color": c.bind("<Motion>", loupe); c.bind("<Button-1>", lambda e: (loupe(e), end(st["c"])))
            else: c.bind("<Button-1>", lambda e: st.update(a=(e.x, e.y))); c.bind("<B1-Motion>", draw); c.bind("<ButtonRelease-1>", lambda e: (draw(e), end(st["r"]) if st.get("r", {}).get("w", 0) > 3 and st["r"]["h"] > 3 else None))
            t.bind("<Escape>", lambda e: end()); c.bind("<Button-3>", lambda e: end()); t.focus_force(); t.grab_set(); ov.cancel = end
        ov.call(build)
        if not ev.wait(120): ov.call(lambda: ov.cancel()); return None
        r = res.get("r")
        if not r: return None
        if mode == "color": return r, None
        c = im.crop((r["x"], r["y"], r["x"] + r["w"], r["y"] + r["h"])); return {**r, "x": r["x"] + v["left"], "y": r["y"] + v["top"]}, c
    finally: ov.busy = False


def crosshair(o):
    def f():
        if ov.cross: ov.cross.destroy(); ov.cross = None
        if not o.get("on"): return
        s, g, th = int(o.get("size") or 10), int(o.get("gap") or 0), max(1, int(o.get("thick") or 2)); n = 2 * (s + g) + th + 12; m = monitors()[int(o.get("screen") or 0) + 1]
        t = ov.top(m["left"] + (m["width"] - n) // 2 + int(o.get("dx") or 0), m["top"] + (m["height"] - n) // 2 + int(o.get("dy") or 0), n, n, clear=True, through=True, hide=False); c = ov.tk.Canvas(t, bg="#000001", highlightthickness=0); c.pack(fill="both", expand=True); q = (n - th) // 2; col, sh = o.get("color") or "#2f6bff", o.get("shape") or "cross"
        def bar(x, y, w, h): (o.get("outline", True) and c.create_rectangle(x - 1, y - 1, x + w, y + h, fill="#000000", outline="#000000")); c.create_rectangle(x, y, x + w - 1, y + h - 1, fill=col, outline=col)
        if sh in ("cross", "both", "tee"): bar(q - g - s, q, s, th); bar(q + th + g, q, s, th); bar(q, q + th + g, th, s); (sh != "tee" and bar(q, q - g - s, th, s))
        if sh in ("dot", "both"): bar(q, q, th, th)
        if sh == "circle": k = n // 2; c.create_oval(k - s, k - s, k + s, k + s, outline=col, width=th); bar(q, q, th, th)
        ov.cross = t
    ov.call(f); return bool(o.get("on"))


def pin(im):
    def f():
        from PIL import ImageTk
        st = {"k": min(1, 900 / max(im.size))}; v = monitors()[1]; t = ov.top(v["left"] + 80, v["top"] + 80, 50, 50, "#1f4bff", hide=False); lb = ov.tk.Label(t, bd=0, bg="#1f4bff"); lb.pack(padx=2, pady=2)
        def show(): w, h = max(24, int(im.width * st["k"])), max(24, int(im.height * st["k"])); t.im = ImageTk.PhotoImage(im.resize((w, h), Image.LANCZOS), master=t); lb.configure(image=t.im); t.geometry(f"{w+4}x{h+4}")
        def wheel(e): st["k"] = max(.05, min(4, st["k"] * (1.1 if e.delta > 0 else 1 / 1.1))); show()
        def shut(e=None): t in ov.pins and ov.pins.remove(t); t.destroy()
        lb.bind("<Button-1>", lambda e: st.update(x=e.x_root - t.winfo_x(), y=e.y_root - t.winfo_y())); lb.bind("<B1-Motion>", lambda e: t.geometry(f"+{e.x_root-st['x']}+{e.y_root-st['y']}")); lb.bind("<MouseWheel>", wheel); lb.bind("<Double-Button-1>", shut); lb.bind("<Button-3>", shut); show(); ov.pins.append(t)
    ov.call(f); return True
def unpin():
    def f(): n = len(ov.pins); [t.destroy() for t in ov.pins]; ov.pins.clear(); return n
    return ov.call(f)


# ================================================================ text recognition & speech
def ocr(im, lang=None):
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat
    from winrt.windows.storage.streams import DataWriter
    im = im.convert("RGBA"); bg = Image.new("RGBA", im.size, "white"); im = Image.alpha_composite(bg, im); k = min(3 if im.height < 400 else 2 if im.height < 900 else 1, 4000 / max(im.size)); im = im.resize((max(40, int(im.width * k)), max(40, int(im.height * k))), Image.LANCZOS) if k != 1 else im
    async def go():
        e = OcrEngine.try_create_from_language(Language(lang)) if lang else OcrEngine.try_create_from_user_profile_languages()
        if not e: raise UserError("Windows has no text recognition for that language. Add it in Settings → Time & language.")
        w = DataWriter(); r, g, b, a = im.split(); w.write_bytes(Image.merge("RGBA", (b, g, r, a)).tobytes()); return await e.recognize_async(SoftwareBitmap.create_copy_from_buffer(w.detach_buffer(), BitmapPixelFormat.BGRA8, im.width, im.height))
    return "\n".join(l.text for l in asyncio.run(go()).lines)

def ocr_langs():
    from winrt.windows.media.ocr import OcrEngine
    return [{"tag": l.language_tag, "name": l.display_name} for l in OcrEngine.available_recognizer_languages]

def voices():
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    return [{"id": v.id, "name": f"{v.display_name.replace('Microsoft ', '')} ({v.language})"} for v in SpeechSynthesizer.all_voices]

def speak(job, o):
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    from winrt.windows.storage.streams import DataReader
    t = (o.get("text") or "").strip()
    if not t: raise UserError("Type something to say.")
    async def go():
        s = SpeechSynthesizer(); v = next((v for v in SpeechSynthesizer.all_voices if v.id == o.get("voice")), None)
        if v: s.voice = v
        s.options.speaking_rate = max(.5, min(6, float(o.get("rate") or 1))); s.options.audio_pitch = max(0, min(2, float(o.get("pitch") or 1)))
        st = await s.synthesize_text_to_stream_async(t); r = DataReader(st.get_input_stream_at(0)); await r.load_async(st.size); b = bytearray(st.size); r.read_bytes(b); return bytes(b)
    f = job.tmp / "s.wav"; f.write_bytes(asyncio.run(go())); from media import ACODEC
    e = o.get("format") or "mp3"; out = outpath("Audio", "speech " + " ".join(t.split()[:5]), "." + e); ff(job, ["-i", f, *ACODEC[e], out]); return [out]


# ================================================================ app mixer
def _com(fn):
    import comtypes
    comtypes.CoInitialize()
    try: return fn()
    finally: comtypes.CoUninitialize()

def mixer():
    from pycaw.pycaw import AudioUtilities
    def f():
        r = {}
        for s in AudioUtilities.GetAllSessions():
            n = s.Process.name() if s.Process else "System sounds"; v = s.SimpleAudioVolume; r.setdefault(n, {"name": n, "vol": round(v.GetMasterVolume(), 3), "mute": bool(v.GetMute())})
        m = AudioUtilities.GetSpeakers().EndpointVolume; return {"master": {"vol": round(m.GetMasterVolumeLevelScalar(), 3), "mute": bool(m.GetMute())}, "apps": sorted(r.values(), key=lambda x: x["name"].lower())}
    return _com(f)

def set_volume(name=None, vol=None, mute=None):
    from pycaw.pycaw import AudioUtilities
    def f():
        if not name:
            m = AudioUtilities.GetSpeakers().EndpointVolume
            if vol is not None: m.SetMasterVolumeLevelScalar(max(0, min(1, float(vol))), None)
            if mute is not None: m.SetMute(int(mute), None)
            return True
        for s in AudioUtilities.GetAllSessions():
            if (s.Process.name() if s.Process else "System sounds") == name:
                if vol is not None: s.SimpleAudioVolume.SetMasterVolume(max(0, min(1, float(vol))), None)
                if mute is not None: s.SimpleAudioVolume.SetMute(int(mute), None)
        return True
    return _com(f)


# ================================================================ mouse, keys & clicker
class _MI(ctypes.Structure): _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("data", W.DWORD), ("flags", W.DWORD), ("time", W.DWORD), ("extra", ctypes.c_void_p)]
class _KI(ctypes.Structure): _fields_ = [("vk", W.WORD), ("scan", W.WORD), ("flags", W.DWORD), ("time", W.DWORD), ("extra", ctypes.c_void_p)]
class _U(ctypes.Union): _fields_ = [("mi", _MI), ("ki", _KI)]
class _IN(ctypes.Structure): _fields_ = [("type", W.DWORD), ("u", _U)]
def _send(*ev): a = (_IN * len(ev))(*ev); return u32.SendInput(len(ev), a, ctypes.sizeof(_IN))
def mouse(flags, dx=0, dy=0, data=0): return _send(_IN(0, _U(mi=_MI(int(dx), int(dy), int(data) & 0xFFFFFFFF, flags, 0, None))))
def key(vk, up=False): return _send(_IN(1, _U(ki=_KI(vk, 0, 2 if up else 0, 0, None))))
def type_text(t):
    b = t.encode("utf-16le")
    for i in range(0, len(b), 2): c = b[i] | b[i + 1] << 8; (key(13), key(13, True)) if c == 10 else (_send(_IN(1, _U(ki=_KI(0, c, 4, 0, None)))), _send(_IN(1, _U(ki=_KI(0, c, 6, 0, None))))); time.sleep(.004)

class Clicker:
    on, count, o = False, 0, {}
    def start(self, o=None):
        if self.on: return
        self.o = o or self.o or {"ms": 100}; self.on, self.count = True, 0; threading.Thread(target=self.run, daemon=True).start(); emit("rec", state=state())
    def stop(self): self.on = False; emit("rec", state=state())
    def toggle(self): self.stop() if self.on else self.start()
    def run(self):
        o = self.o; ms, jit = max(1, float(o.get("ms") or 100)), float(o.get("jitter") or 0) / 100; dn, up = {"left": (2, 4), "right": (8, 16), "middle": (32, 64)}[o.get("button") or "left"]; lim = int(o.get("limit") or 0); vk = VK.get((o.get("key") or "").upper()) if o.get("what") == "key" else None
        if o.get("what") == "key" and not vk: self.on = False; emit("toast", text="Pick a key for the clicker"); emit("rec", state=state()); return
        t = time.perf_counter() + float(o.get("delay") or 0); ctypes.windll.winmm.timeBeginPeriod(1)
        while self.on:
            while self.on and (d := t - time.perf_counter()) > 0: time.sleep(min(d, .05))
            if not self.on: break
            if o.get("fixed") and not vk: u32.SetCursorPos(int(o.get("x") or 0), int(o.get("y") or 0))
            for _ in range(2 if o.get("double") else 1):
                if vk: key(vk); time.sleep(min(.02, ms / 3000)); key(vk, True)
                else: mouse(dn); time.sleep(min(.012, ms / 4000)); mouse(up)
            self.count += 1
            if lim and self.count >= lim: break
            t = max(t + ms / 1000 * (1 + random.uniform(-jit, jit)), time.perf_counter() - .05)
        self.on = False; ctypes.windll.winmm.timeEndPeriod(1); emit("rec", state=state())
clicker = Clicker()


# ================================================================ hotkeys
VK = {**{f"F{i}": 0x6F + i for i in range(1, 25)}, **{chr(c): c for c in [*range(48, 58), *range(65, 91)]}, "SPACE": 32, "ENTER": 13, "TAB": 9, "INSERT": 45, "DELETE": 46, "HOME": 36, "END": 35, "PAGEUP": 33, "PAGEDOWN": 34, "UP": 38, "DOWN": 40, "LEFT": 37, "RIGHT": 39, "PAUSE": 19, "PRINTSCREEN": 44, "`": 192, "-": 189, "=": 187}
MOD = {"CTRL": 2, "SHIFT": 4, "ALT": 1, "WIN": 8}
class Hotkeys:
    def __init__(self): self.acts, self.bad, self.tid, self.ready, self.map, self.extra = {}, [], 0, threading.Event(), {}, lambda: []
    def start(self, acts): self.acts = acts; threading.Thread(target=self.run, daemon=True).start(); self.ready.wait(3)
    def reload(self): self.ready.clear(); u32.PostThreadMessageW(self.tid, 0x8001, 0, 0); self.ready.wait(2); return self.bad
    def bind(self):
        self.bad = []
        for i in self.map: u32.UnregisterHotKey(None, i)
        self.map = {}
        for i, (n, s, f) in enumerate([*((n, settings["hotkeys"].get(n), f) for n, f in self.acts.items()), *(("key:" + s, s, f) for s, f in self.extra())], 1):
            s = (s or "").upper()
            if not s: continue
            *ms, k = s.split("+"); 
            if k not in VK or not u32.RegisterHotKey(None, i, sum(MOD.get(m, 0) for m in ms) | 0x4000, VK[k]): self.bad.append(n)
            else: self.map[i] = f
        self.ready.set()
    def run(self):
        self.tid = k32.GetCurrentThreadId(); m = W.MSG(); u32.PeekMessageW(ctypes.byref(m), None, 0, 0, 0); self.bind()
        while u32.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
            if m.message == 0x8001: self.bind()
            elif m.message == 0x312:
                def go(f=self.map.get(m.wParam, lambda: None)):
                    try: f()
                    except UserError as e: toast(str(e))
                    except Exception as e: toast(f"Hotkey failed: {e}")
                threading.Thread(target=go, daemon=True).start()
hotkeys = Hotkeys()


def state():
    return {"rec": recorder.on, "rec_kind": recorder.meta.get("kind"), "rec_t0": recorder.t0, "level": round(recorder.feed.level, 3) if recorder.on and recorder.feed else 0, "warn": recorder.feed.warn if recorder.on else [], "clip": clips.want, "clip_live": clips.on, "clip_err": clips.err, "clip_warn": clips.rec.feed.warn if clips.on else [],
            "lapse": _lapse["on"], "lapse_n": _lapse["n"], "click": clicker.on, "click_n": clicker.count, "cross": bool(ov.cross), "pins": len(ov.pins), "bar": bool(getattr(__import__("sys").modules.get("auto"), "_bar", {}).get("on"))}
