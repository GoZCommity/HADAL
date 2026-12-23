"""Shared plumbing: paths, settings, the event feed, jobs and the ffmpeg runner."""
import json, os, re, shutil, subprocess, sys, tempfile, threading, time, traceback, uuid
from pathlib import Path

HOME = Path(os.environ.get("TANTO_HOME") or Path.home() / "Tanto")
# folders from the app's earlier names, newest first
OLD = [Path(p) for p in os.environ["TANTO_OLD"].split(";")] if os.environ.get("TANTO_OLD") else [Path.home() / "Bluejay", Path.home() / "Hadal"]
if (os.environ.get("TANTO_OLD") or not os.environ.get("TANTO_HOME")) and not HOME.exists():
    if _was := next((p for p in OLD if (p / "settings.json").exists()), None):
        try: os.rename(_was, HOME)
        except OSError: HOME = _was  # something in it is open: carry on there and try again next time
HOME.mkdir(parents=True, exist_ok=True)
TMP = Path(tempfile.gettempdir()) / "tanto-work"
TMP.mkdir(parents=True, exist_ok=True)
NOWIN = 0x08000000  # CREATE_NO_WINDOW


class UserError(Exception):
    """An error whose text is meant for the person using the app."""


# ---------------------------------------------------------------- settings
DEFAULTS = {
    "out": str(HOME), "clip_seconds": 30, "clip_fps": 60, "clip_mic": False, "clip_auto": False,
    "hotkeys": {"clip": "Ctrl+Shift+F9", "record": "Ctrl+Shift+F10", "shot": "Ctrl+Shift+F11",
                "ocr": "Ctrl+Shift+F12", "click": "Ctrl+Shift+F8", "open": "Ctrl+Shift+Space"},
    "tray": False, "toasts": True, "updates": True, "addons": True, "recipes": [], "watch": [], "sounds": [], "win": None, "theme": "dark", "zoom": 100, "calm": False, "after": "show", "favs": ["studio", "captions", "shrink", "clips", "record", "shot", "phone", "recipes"],
    "recent": [], "store": {},
}
_sfile = HOME / "settings.json"
_slock = threading.RLock()


def _moved(v):
    """Points saved paths inside an earlier folder at the current one."""
    if isinstance(v, dict): return {k: _moved(x) for k, x in v.items()}
    if isinstance(v, list): return [_moved(x) for x in v]
    if isinstance(v, str):
        for o in OLD:
            if o != HOME and not o.exists() and re.match(re.escape(str(o)) + r"(?=[\\/]|$)", v.replace("/", "\\"), re.I): return str(HOME) + v[len(str(o)):]
    return v


def _load():
    s = json.loads(json.dumps(DEFAULTS))
    try:
        saved = json.loads(_sfile.read_text("utf-8"))
        hk = {**s["hotkeys"], **saved.get("hotkeys", {})}
        s.update({k: v for k, v in saved.items() if k in DEFAULTS})
        s["hotkeys"] = hk
        for k in ("out", "watch", "sounds", "recipes", "recent", "store"): s[k] = _moved(s[k])
    except FileNotFoundError:
        pass
    except Exception:
        shutil.copy(_sfile, _sfile.with_suffix(".broken.json"))
    return s


settings = _load()


def save_settings(patch=None):
    with _slock:
        if patch:
            settings.update({k: v for k, v in patch.items() if k in DEFAULTS})
        tmp = _sfile.with_suffix(".tmp")
        tmp.write_text(json.dumps(settings, indent=1), "utf-8")
        os.replace(tmp, _sfile)
    return settings


# ---------------------------------------------------------------- events
_events, _ecv, _eseq = [], threading.Condition(), 0


def emit(kind, **data):
    global _eseq
    with _ecv:
        _eseq += 1
        _events.append({"seq": _eseq, "kind": kind, **data})
        del _events[:-400]
        _ecv.notify_all()


def wait_events(since, timeout=20):
    with _ecv:
        if since < 0 or since > _eseq:
            return _eseq, []
        _ecv.wait_for(lambda: _eseq > since, timeout)
        return _eseq, [e for e in _events if e["seq"] > since]


# ---------------------------------------------------------------- output names
def outdir(sub):
    if getattr(making, "dir", None): return Path(making.dir)  # previews keep their files to themselves
    d = Path(settings["out"]) / sub
    d.mkdir(parents=True, exist_ok=True)
    return d


_reserved, _rlock = set(), threading.Lock()
making, made = threading.local(), set()  # what recipes create, so watched folders never react to their own results


def outpath(sub, stem, ext):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(stem)).strip(" .")[:120] or "output"
    d, n = outdir(sub), 1
    with _rlock:
        while True:
            p = d / f"{stem}{'' if n == 1 else f' ({n})'}{ext}"
            if not p.exists() and str(p) not in _reserved:
                _reserved.add(str(p))
                if getattr(making, "on", False): made.add(str(p))
                return p
            n += 1


def stamp():
    return time.strftime("%Y-%m-%d %H.%M.%S")


# ---------------------------------------------------------------- jobs
class Cancelled(Exception):
    pass


class Job:
    def __init__(self, tool, title):
        self.id, self.tool, self.title = uuid.uuid4().hex[:10], tool, title
        self.status, self.progress, self.note = "running", 0.0, ""
        self.outputs, self.error, self.data = [], None, None
        self.t0, self.t1 = time.time(), None
        self.cancelled, self.proc = threading.Event(), None
        self._last = 0
        self._tmp = None

    @property
    def tmp(self):
        if not self._tmp:
            self._tmp = Path(tempfile.mkdtemp(prefix="job-", dir=TMP))
        return self._tmp

    def view(self):
        return {"id": self.id, "tool": self.tool, "title": self.title, "status": self.status,
                "progress": round(self.progress, 4), "note": self.note, "error": self.error, "data": self.data,
                "outputs": [{"path": str(p), "name": Path(p).name, "size": Path(p).stat().st_size if Path(p).is_file() else 0,
                             "dir": Path(p).is_dir()} for p in self.outputs if Path(p).exists()],
                "secs": round((self.t1 or time.time()) - self.t0, 1)}

    def step(self, p=None, note=None):
        if self.cancelled.is_set():
            raise Cancelled()
        if p is not None:
            self.progress = max(0, min(1, p))
        if note is not None:
            self.note = note
        if time.time() - self._last > .15:
            self._last = time.time()
            emit("job", job=self.view())

    def cancel(self):
        self.cancelled.set()
        if self.proc and self.proc.poll() is None:
            self.proc.kill()


jobs = {}
_gate = threading.Semaphore(3)


def start_job(tool, title, fn):
    job = Job(tool, title)
    jobs[job.id] = job
    for k in list(jobs)[:-80]:
        if jobs[k].status != "running":
            jobs.pop(k)

    def run():
        try:
            with _gate:
                job.step(0)
                r = fn(job)
                if isinstance(r, dict):
                    job.data = r
                elif r:
                    job.outputs = [str(x) for x in r]
            job.status, job.progress = "done", 1
        except Cancelled:
            job.status = "cancelled"
        except UserError as e:
            job.status, job.error = ("cancelled", None) if job.cancelled.is_set() else ("error", str(e))
        except Exception as e:
            traceback.print_exc()
            job.status, job.error = "error", f"{type(e).__name__}: {e}"
        finally:
            job.t1 = time.time()
            if job._tmp:
                shutil.rmtree(job._tmp, ignore_errors=True)
            emit("job", job=job.view())

    threading.Thread(target=run, daemon=True).start()
    return job


# ---------------------------------------------------------------- ffmpeg
OWN_FFMPEG = Path(os.environ.get("LOCALAPPDATA", str(HOME))) / "Tanto ffmpeg"  # where Get FFmpeg puts it
def _find(name):
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    for d in (Path(sys.executable).parent, base, Path(sys.executable).parent / "bin", OWN_FFMPEG):
        if (d / f"{name}.exe").exists():
            return str(d / f"{name}.exe")
    w = shutil.which(name)
    if w:
        return w
    winget = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WinGet"
    if os.path.exists(link := winget / "Links" / f"{name}.exe"): return str(link)
    # Windows can refuse to follow that link (error 448), so look at the real files too
    return next((str(p) for p in winget.glob(f"Packages/*FFmpeg*/*/bin/{name}.exe")), None)


FFMPEG, FFPROBE = _find("ffmpeg"), _find("ffprobe")


def find_ffmpeg():
    """Looks again after an install and tells every module that imported the old value."""
    a, b = _find("ffmpeg"), _find("ffprobe")
    for m in list(sys.modules.values()):
        if getattr(m, "__dict__", {}).get("need_ffmpeg") is need_ffmpeg: m.FFMPEG, m.FFPROBE = a, b
    return bool(a and b)


def need_ffmpeg():
    if not FFMPEG or not FFPROBE:
        raise UserError("This tool needs FFmpeg, a free add-on. Click Get FFmpeg on the Home page.")


def probe(path):
    need_ffmpeg()
    if not Path(path).is_file():
        raise UserError(f"File not found: {Path(path).name}")
    r = subprocess.run([FFPROBE, "-v", "error", "-of", "json", "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NOWIN)
    try:
        j = json.loads(r.stdout or "{}")
    except ValueError:
        j = {}
    if not j.get("streams"):
        raise UserError(f"{Path(path).name} isn't a media file Tanto can read.")
    v = next((s for s in j["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    a = next((s for s in j["streams"] if s["codec_type"] == "audio"), None)
    f = j["format"]
    out = {"duration": float(f.get("duration") or (v or a or {}).get("duration") or 0), "size": int(f.get("size", 0)),
           "bitrate": int(f.get("bit_rate") or 0), "format": f.get("format_long_name"), "video": bool(v), "audio": bool(a),
           "tags": f.get("tags", {}), "streams": j["streams"]}
    if v:
        w, h = v["width"], v["height"]
        rot = next((abs(int(d.get("rotation", 0))) for d in v.get("side_data_list", []) if "rotation" in d), 0)
        if rot in (90, 270):
            w, h = h, w
        n, d = (v.get("avg_frame_rate") or "0/1").split("/")
        fps = float(n) / float(d) if float(d) else 0
        out.update(w=w, h=h, fps=round(fps, 3) or 30, vcodec=v["codec_name"], pix=v.get("pix_fmt"))
    if a:
        out.update(acodec=a["codec_name"], rate=int(a.get("sample_rate", 0)), ch=a.get("channels"))
    return out


def ff(job, args, dur=0, lo=0.0, hi=1.0, cwd=None):
    """Run ffmpeg, mapping its progress into lo..hi of the job."""
    need_ffmpeg()
    job.step()
    p = subprocess.Popen([FFMPEG, "-hide_banner", "-y", "-loglevel", "error", "-nostats", "-progress", "pipe:1", *map(str, args)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         encoding="utf-8", errors="replace", creationflags=NOWIN, cwd=str(cwd or job.tmp))
    job.proc, err = p, []
    t = threading.Thread(target=lambda: err.extend(p.stderr), daemon=True)
    t.start()
    try:
        for line in p.stdout:
            if line.startswith("out_time_us=") and dur > 0:
                try:
                    job.step(lo + (hi - lo) * min(1, int(line[12:]) / 1e6 / dur))
                except ValueError:
                    pass
            elif job.cancelled.is_set():
                raise Cancelled()
        p.wait()
    except Cancelled:
        p.kill()
        raise
    t.join(2)
    if job.cancelled.is_set():
        raise Cancelled()
    if p.returncode:
        lines = [re.sub(r"^\[[^\]]*\]\s*", "", x.strip()) for x in err if x.strip()]
        raise UserError("FFmpeg couldn't finish: " + (" · ".join(lines[:3])[:400] or f"exit code {p.returncode}"))
    job.step(hi)


_hw = None


def hw_encoder():
    """First hardware H.264 encoder that really works here, else libx264."""
    global _hw
    if _hw is None:
        need_ffmpeg()
        for e in ("h264_nvenc", "h264_amf", "h264_qsv"):
            r = subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:d=0.2", "-pix_fmt", "nv12",
                                "-c:v", e, "-f", "null", "-"], capture_output=True, creationflags=NOWIN)
            if r.returncode == 0:
                _hw = e
                break
        else:
            _hw = "libx264"
    return _hw


def secs(v, default=0.0):
    """'90', '1:30' or '0:01:30.5' to seconds."""
    if v in (None, ""):
        return default
    try:
        t = 0.0
        for part in str(v).strip().split(":"):
            t = t * 60 + float(part)
        return t
    except ValueError:
        raise UserError(f"“{v}” isn't a time. Use seconds or m:ss.")
