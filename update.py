"""Updates: looks at the newest GitHub release, downloads its installer, checks it and hands over to it."""
import hashlib, json, os, re, subprocess, sys, threading, time, urllib.request
from pathlib import Path
from core import *

VERSION = "2.1.1"
REPO = "GoZCommity/HADAL"  # the GitHub repository releases come from
REPO_ID = 1508091093  # stays the same if the repository is ever renamed
ASSET = "Tanto-Setup.exe"
state = {"version": VERSION, "latest": None, "notes": "", "page": f"https://github.com/{REPO}/releases/latest", "checked": 0, "can": False}
quit_app = None  # set by main when running as a desktop app
_found = {}

def number(v): return tuple(int(x) for x in re.findall(r"\d+", v.split("-")[0])[:3])
def installed(): return bool(getattr(sys, "frozen", False)) and (Path(sys.executable).parent / "unins000.exe").exists()

def check():
    """Asks GitHub for the newest release. Raises UserError when it can't be reached."""
    try:
        with urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repositories/{REPO_ID}/releases/latest", headers={"User-Agent": "Tanto", "Accept": "application/vnd.github+json"}), timeout=12) as r: j = json.load(r)
    except urllib.error.HTTPError as e: raise UserError("No release has been published yet." if e.code == 404 else "GitHub is busy. Try again in a while.")
    except (OSError, ValueError): raise UserError("Couldn't reach GitHub. Check your connection.")
    tag = str(j.get("tag_name", "")); new = bool(number(tag)) and number(tag) > number(VERSION); A = [x for x in j.get("assets", []) if str(x.get("name")).endswith("-Setup.exe")]; a = next((x for x in A if x["name"] == ASSET), A[0] if A else None)  # any name, in case the app is renamed again
    _found.clear()
    if new and a: _found.update(url=a["browser_download_url"], size=a["size"], sha=(a.get("digest") or "").removeprefix("sha256:"), version=tag.lstrip("v"))
    state.update(latest=tag.lstrip("v") if new else None, notes=(j.get("body") or "")[:4000], checked=time.time(), can=bool(_found) and installed()); emit("update", update=state); return state

def install():
    """Downloads the new installer, verifies it, then closes Tanto and lets it run."""
    if not _found: raise UserError("There's no update to install.")
    if not installed(): raise UserError("This copy wasn't installed with the Tanto installer. Download the new one from the release page.")
    f = dict(_found)
    if not re.match(rf"https://github\.com/{REPO.split('/')[0]}/[\w.-]+/releases/download/", f["url"]) or not re.fullmatch(r"[0-9a-f]{64}", f["sha"]): raise UserError("That release can't be verified, so Tanto won't install it.")

    def go(job):
        p = TMP / f"Tanto-Setup-{f['version']}.exe"; h = hashlib.sha256(); n = 0
        try:
            with urllib.request.urlopen(urllib.request.Request(f["url"], headers={"User-Agent": "Tanto"}), timeout=30) as r, open(p, "wb") as o:
                while b := r.read(1 << 18): o.write(b); h.update(b); n += len(b); job.step(min(.98, n / f["size"]), "Downloading the update")
        except OSError: raise UserError("The download stopped. Try again.")
        if h.hexdigest() != f["sha"]: p.unlink(missing_ok=True); raise UserError("The download didn't match the published release, so it was thrown away.")
        import capture as c
        if c.recorder.on: raise UserError("Stop your recording first, then update.")
        subprocess.Popen([str(p), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/relaunch=1", f"/DIR={Path(sys.executable).parent}"], creationflags=NOWIN)
        if quit_app: threading.Timer(.6, quit_app).start()
        return []
    return start_job("update", f"Update to {f['version']}", go).view()

def watch():
    """Quiet check shortly after start, then twice a day."""
    time.sleep(6)
    while True:
        if settings.get("updates", True):
            try: check()
            except UserError: pass
        time.sleep(43200)

FFMPEG_ZIP = ("https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-full_build-shared.zip", "d010a19b78d5eae62dca8d4c7f195acd56dae8ed6fb85f72821edd9437da2898")
def get_ffmpeg():
    """Downloads one known FFmpeg build, checks it byte for byte and unpacks it into Tanto's own folder. No restart, no admin rights."""
    def go(job):
        import shutil, zipfile
        z = job.tmp / "ffmpeg.zip"; new = job.tmp / "bin"; new.mkdir(); h = hashlib.sha256(); n = 0
        try:
            with urllib.request.urlopen(urllib.request.Request(FFMPEG_ZIP[0], headers={"User-Agent": "Tanto"}), timeout=30) as r, open(z, "wb") as o:
                size = int(r.headers.get("Content-Length") or 105e6)
                while b := r.read(1 << 18): o.write(b); h.update(b); n += len(b); job.step(min(.94, n / size), f"Downloading FFmpeg, {n / 1e6:.0f} of {size / 1e6:.0f} MB")
        except OSError: raise UserError("The download stopped. Check your connection and try again.")
        if h.hexdigest() != FFMPEG_ZIP[1]: raise UserError("The download didn't match the file Tanto expects, so it was thrown away. Try again later.")
        job.step(.95, "Unpacking")
        with zipfile.ZipFile(z) as f:
            for m in f.namelist():
                q = m.split("/")
                if len(q) == 3 and q[1] == "bin" and (q[2].endswith(".dll") or q[2] in ("ffmpeg.exe", "ffprobe.exe")):
                    with f.open(m) as a, open(new / q[2], "wb") as b: shutil.copyfileobj(a, b)
        try: ok = subprocess.run([str(new / "ffmpeg.exe"), "-version"], capture_output=True, creationflags=NOWIN, timeout=60).returncode == 0
        except (OSError, subprocess.TimeoutExpired): ok = False
        if not ok: raise UserError("FFmpeg downloaded but won't start on this PC. Your antivirus may be blocking it.")
        shutil.rmtree(OWN_FFMPEG, True); shutil.move(str(new), str(OWN_FFMPEG))
        if not find_ffmpeg(): raise UserError("FFmpeg couldn't be set up. Try again.")
        emit("ffmpeg"); return []
    with _one: return (ffmpeg_job() or start_job("ffmpeg", "Get FFmpeg", go)).view()

_one = threading.Lock()
def ffmpeg_job(): return next((j for j in list(jobs.values()) if j.tool == "ffmpeg" and j.status == "running"), None)
def autoget(waits=(2, 60, 300, 1800)):
    """Fetches FFmpeg by itself when this PC doesn't have it. A download that stops is tried again later; one the person cancels is left alone."""
    for w in waits:
        time.sleep(w)
        if find_ffmpeg() or not settings.get("addons", True): return
        j = jobs[get_ffmpeg()["id"]]
        while j.status == "running": time.sleep(.5)
        if j.status != "error": return
