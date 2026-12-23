"""Updates: looks at the newest GitHub release, downloads its installer, checks it and hands over to it."""
import hashlib, json, os, re, subprocess, sys, threading, time, urllib.request
from pathlib import Path
from core import *

VERSION = "2.0.0"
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

def get_ffmpeg():
    """Installs FFmpeg with winget, then makes every module see it without a restart."""
    def go(job):
        job.step(.05, "Windows is downloading FFmpeg. This takes a minute or two")
        try: r = subprocess.run(["winget", "install", "--id", "Gyan.FFmpeg", "-e", "--silent", "--accept-source-agreements", "--accept-package-agreements"], capture_output=True, creationflags=NOWIN, timeout=900)
        except FileNotFoundError: raise UserError("Windows Package Manager isn't on this PC. Get FFmpeg from ffmpeg.org and put ffmpeg.exe and ffprobe.exe next to Tanto.exe.")
        except subprocess.TimeoutExpired: raise UserError("That took too long. Try again.")
        if not find_ffmpeg(): raise UserError(f"FFmpeg didn't install (code {r.returncode}). Check your connection and try again.")
        emit("ffmpeg"); return []
    return start_job("ffmpeg", "Install FFmpeg", go).view()
