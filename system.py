"""Files, PDFs and Windows itself."""
import ctypes, hashlib, os, platform, re, shutil, subprocess, threading, time, winreg, zipfile
from collections import defaultdict
from ctypes import wintypes as W
from pathlib import Path
import psutil
from core import *
from core import NOWIN

u32, k32, shell = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.shell32


# ---------------------------------------------------------------- live stats
_prev = {}
def stats():
    n, d, t = psutil.net_io_counters(), psutil.disk_io_counters(), time.time()
    cur = {"t": t, "rx": n.bytes_recv, "tx": n.bytes_sent, "r": d.read_bytes, "w": d.write_bytes}; p = dict(_prev) or cur; dt = max(.2, t - p["t"]); _prev.update(cur)
    m = psutil.virtual_memory()
    return {"cpu": psutil.cpu_percent(), "cores": psutil.cpu_percent(percpu=True), "ram": m.percent, "ram_used": m.used, "ram_total": m.total, **{k: max(0, (cur[k] - p[k]) / dt) for k in ("rx", "tx", "r", "w")},
            "disks": disks(), "uptime": t - psutil.boot_time(), "procs": len(psutil.pids())}


def disks():
    r = []
    for p in psutil.disk_partitions():
        try: u = psutil.disk_usage(p.mountpoint); r.append({"name": p.device.rstrip("\\"), "used": u.used, "total": u.total, "free": u.free})
        except OSError: pass
    return r


_pc = {}
def processes():
    g = defaultdict(lambda: {"cpu": 0, "ram": 0, "pids": []}); n = psutil.cpu_count(); alive = set()
    for p in psutil.process_iter(["pid", "name", "memory_info"]):
        if p.pid == 0: continue
        alive.add(p.pid); q = _pc.setdefault(p.pid, p)
        try: e = g[p.info["name"] or "?"]; e["cpu"] += q.cpu_percent() / n; e["ram"] += p.info["memory_info"].rss if p.info["memory_info"] else 0; e["pids"].append(p.pid)
        except (psutil.Error, OSError): pass
    for k in set(_pc) - alive: _pc.pop(k)
    return sorted(({"name": k, "cpu": round(v["cpu"], 1), "ram": v["ram"], "pids": v["pids"]} for k, v in g.items()), key=lambda x: -x["ram"])


PROTECT = {"system", "registry", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "smss.exe", "svchost.exe", "dwm.exe", "memory compression", "fontdrvhost.exe"}
def kill(pids):
    n = 0
    for i in pids:
        try:
            p = psutil.Process(int(i))
            if p.name().lower() in PROTECT: raise UserError(f"{p.name()} is part of Windows, so Tanto won't end it.")
            if p.pid == os.getpid(): raise UserError("That's Tanto itself.")
            p.terminate(); n += 1
        except psutil.NoSuchProcess: pass
        except psutil.AccessDenied: raise UserError("Windows wouldn't allow it. That app may be running as administrator.")
    return n


def _reg(root, path, name):
    try:
        with winreg.OpenKey(root, path) as k: return winreg.QueryValueEx(k, name)[0]
    except OSError: return None


def specs():
    H = winreg.HKEY_LOCAL_MACHINE; cv = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"; bios = r"HARDWARE\DESCRIPTION\System\BIOS"; gp = []
    for i in range(6):
        b = rf"SYSTEM\CurrentControlSet\Control\Class\{{4d36e968-e325-11ce-bfc1-08002be10318}}\{i:04d}"; n = _reg(H, b, "DriverDesc"); v = _reg(H, b, "HardwareInformation.qwMemorySize")
        if n and v: gp.append(f"{n} ({v/2**30:.0f} GB)")
    build = int(_reg(H, cv, "CurrentBuildNumber") or 0); f = psutil.cpu_freq(); bat = psutil.sensors_battery()
    r = {"Computer": platform.node(), "Windows": f"Windows {'11' if build >= 22000 else '10'} {_reg(H, cv, 'DisplayVersion') or ''} (build {build})", "Processor": (_reg(H, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString") or "").strip(),
         "Cores": f"{psutil.cpu_count(False)} cores, {psutil.cpu_count()} threads" + (f", {f.max/1000:.1f} GHz" if f else ""), "Graphics": ", ".join(gp) or "Not found", "Memory": f"{psutil.virtual_memory().total/2**30:.0f} GB", "Motherboard": f"{_reg(H, bios, 'BaseBoardManufacturer') or ''} {_reg(H, bios, 'BaseBoardProduct') or ''}".strip(), "BIOS": f"{_reg(H, bios, 'BIOSVersion') or ''} ({_reg(H, bios, 'BIOSReleaseDate') or ''})"}
    for d in disks():
        if d["total"] >= 1e9: r["Drive " + d["name"]] = f"{d['free']/1e9:.0f} GB free of {d['total']/1e9:.0f} GB"
    r["Screen"] = f"{u32.GetSystemMetrics(0)} × {u32.GetSystemMetrics(1)}"
    if bat: r["Battery"] = f"{bat.percent:.0f}%" + (" charging" if bat.power_plugged else "")
    return r


# ---------------------------------------------------------------- disk map & finders
SKIP = {"$recycle.bin", "system volume information"}
def walk(root, job=None):
    st = [str(root)]; n = 0
    while st:
        d = st.pop()
        try: it = list(os.scandir(d))
        except OSError: continue
        for e in it:
            try:
                if e.is_junction() or e.is_symlink(): continue
                if e.is_dir(follow_symlinks=False):
                    if e.name.lower() not in SKIP: st.append(e.path)
                else: s = e.stat(follow_symlinks=False); n += 1; yield e.path, s.st_size, s.st_mtime
            except OSError: continue
            if job and n % 3000 == 0: job.step(None, f"{n:,} files")


def folder(p):
    p = Path(p or "")
    if not str(p).strip(".") or not p.is_dir(): raise UserError("Pick a folder first.")
    return p


def diskmap(job, root):
    root = folder(root); size, base = defaultdict(int), str(root).rstrip("\\"); L = len(base); files = 0; kinds = defaultdict(int); top = defaultdict(list)
    for f, s, _ in walk(root, job):
        files += 1; kinds[Path(f).suffix.lower() or "(none)"] += s; parts = f[L:].strip("\\").split("\\")
        for i in range(1, min(len(parts), 4) + 1): size["\\".join(parts[:i])] += s
    tree = {}
    for k, s in size.items(): top[k.rpartition("\\")[0]].append((s, k))
    def kids(k, d): return [{"n": c.rpartition("\\")[2], "p": base + "\\" + c, "s": s, "k": kids(c, d + 1) if d < 3 else []} for s, c in sorted(top.get(k, []), reverse=True)[:60 if d == 0 else 24] if s]
    return {"root": str(root), "files": files, "total": sum(kinds.values()), "tree": kids("", 0), "kinds": sorted(([k, v] for k, v in kinds.items()), key=lambda x: -x[1])[:12]}


def bigfiles(job, root, mb=100, days=0):
    old = time.time() - float(days or 0) * 86400; r = [(s, f, m) for f, s, m in walk(folder(root), job) if s >= float(mb or 0) * 1e6 and (not days or m < old)]
    r.sort(reverse=True); return {"count": len(r), "total": sum(x[0] for x in r), "files": [{"path": f, "size": s, "time": m} for s, f, m in r[:500]]}


def _hash(p, n=None, algo="blake2b"):
    h = hashlib.new(algo)
    with open(p, "rb") as f:
        while b := f.read(min(n, 1 << 20) if n else 1 << 20):
            h.update(b)
            if n: break
    return h.hexdigest()


def dupes(job, root, kb=100):
    by = defaultdict(list)
    for f, s, m in walk(folder(root), job):
        if s >= max(1, float(kb or 0) * 1000): by[s].append((m, f))
    c = [(s, v) for s, v in by.items() if len(v) > 1]; g = []
    for i, (s, v) in enumerate(sorted(c, reverse=True)):
        job.step(i / len(c), "Comparing contents"); q = defaultdict(list)
        for m, f in v:
            try: q[_hash(f, 65536)].append((m, f))
            except OSError: pass
        for w in q.values():
            if len(w) < 2: continue
            z = defaultdict(list)
            for m, f in w:
                job.step()
                try: z[_hash(f)].append((m, f))
                except OSError: pass
            g += [{"size": s, "files": [{"path": f, "time": m} for m, f in sorted(x)]} for x in z.values() if len(x) > 1]
    return {"groups": g[:400], "waste": sum(x["size"] * (len(x["files"]) - 1) for x in g), "count": len(g)}


def empties(job, root):
    root = folder(root); r = []; full = set()
    for d, sub, fs in os.walk(root, topdown=False):
        job.step()
        if fs or any(os.path.join(d, s) in full or os.path.islink(os.path.join(d, s)) or os.path.isjunction(os.path.join(d, s)) for s in sub): full.add(d)
        elif d != str(root) and not any(x.lower() in SKIP for x in Path(d).parts): r.append(d)
    return {"folders": r[:2000]}


class _FO(ctypes.Structure):
    _fields_ = [("hwnd", W.HWND), ("wFunc", W.UINT), ("pFrom", W.LPCWSTR), ("pTo", W.LPCWSTR), ("fFlags", ctypes.c_ushort), ("any", W.BOOL), ("map", ctypes.c_void_p), ("title", W.LPCWSTR)]
def recycle(paths):
    ps = [str(Path(p)) for p in paths if os.path.exists(p)]
    if not ps: raise UserError("Those files are already gone.")
    b = ctypes.create_unicode_buffer("\0".join(ps) + "\0\0"); op = _FO(None, 3, ctypes.cast(b, W.LPCWSTR), None, 0x40 | 0x10 | 0x400 | 0x4, False, None, None)
    if shell.SHFileOperationW(ctypes.byref(op)) or op.any: raise UserError("Windows couldn't move everything to the Recycle Bin. A file may be in use.")
    return len(ps)


# ---------------------------------------------------------------- sorter & rename (both undoable)
KINDS = {"Pictures": "jpg jpeg png gif webp bmp svg heic avif tif tiff psd ico raw", "Videos": "mp4 mkv mov avi webm wmv flv m4v ts", "Music": "mp3 wav flac m4a ogg opus aac wma mid", "Documents": "pdf doc docx txt rtf odt xls xlsx csv ppt pptx md epub", "Archives": "zip rar 7z tar gz bz2 xz iso", "Programs": "exe msi msix appx bat cmd ps1 jar apk", "Code": "py js ts html css json xml c cpp h cs java rs go lua sh yml yaml rbxl rbxm", "3D & fonts": "stl obj fbx blend 3mf gltf glb ttf otf woff woff2"}
EXT = {e: k for k, v in KINDS.items() for e in v.split()}
_undo = []

def guard(p):
    p = Path(p).resolve(); bad = [Path(os.environ.get(k, "C:/Windows")).resolve() for k in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "APPDATA", "LOCALAPPDATA") if os.environ.get(k)]
    tmp = TMP.parent.resolve()
    if len(p.parts) < 3 or p == Path.home() or (any(p == b or b in p.parents for b in bad) and tmp not in p.parents): raise UserError("That folder belongs to Windows or your apps, so Tanto won't move files in it.")
    return p


def sort_plan(root, by="kind"):
    root = guard(folder(root)); r = []
    for e in sorted(os.scandir(root), key=lambda e: e.name.lower()):
        if not e.is_file() or e.name.lower() == "desktop.ini" or e.name.startswith("~$"): continue
        x = Path(e.name).suffix.lower().lstrip("."); d = {"kind": lambda: EXT.get(x, "Other"), "ext": lambda: x.upper() or "No extension", "month": lambda: time.strftime("%Y-%m", time.localtime(e.stat().st_mtime)), "letter": lambda: e.name[0].upper() if e.name[0].isalpha() else "#"}[by]()
        r.append({"from": e.path, "name": e.name, "to": d})
    return r


def _free(p):
    q, n = p, 2
    while q.exists(): q = p.with_name(f"{p.stem} ({n}){p.suffix}"); n += 1
    return q


def _moves(pairs):
    done = []
    try:
        for a, b in pairs: b.parent.mkdir(exist_ok=True); shutil.move(a, b); done.append((str(b), str(a)))
    except OSError as e:
        if done: _undo.append(done)
        raise UserError(f"Stopped after {len(done)} files: {e.strerror or e}. You can undo those.")
    if done: _undo.append(done)
    return len(done)

def sort_run(root, by="kind"): root = Path(root); return _moves([(x["from"], _free(root / x["to"] / x["name"])) for x in sort_plan(root, by)])


def rename_plan(files, o):
    r = []; seen = set(); src = {str(Path(f)).lower() for f in files}
    for n, f in enumerate(files):
        p = Path(f); s = p.stem
        if o.get("find"):
            if o.get("regex"):
                try: s = re.sub(o["find"], o.get("repl") or "", s)
                except re.error as e: raise UserError(f"That pattern isn't valid: {e}")
            else: s = s.replace(o["find"], o.get("repl") or "")
        if o.get("pattern"): s = o["pattern"].replace("{name}", s).replace("{n}", str(int(o.get("start") or 1) + n).zfill(int(o.get("pad") or 2))).replace("{date}", time.strftime("%Y-%m-%d", time.localtime(p.stat().st_mtime)))
        s = {"lower": str.lower, "upper": str.upper, "title": str.title}.get(o.get("case"), lambda x: x)(s); s = re.sub(r'[<>:"/\\|?*]', "_", s).strip(" .") or p.stem; q = p.with_name(s + p.suffix)
        bad = str(q).lower() in seen or (q.exists() and str(q).lower() not in src); seen.add(str(q).lower()); r.append({"from": str(p), "name": p.name, "new": q.name, "clash": bad})
    return r


def rename_run(files, o):
    pl = rename_plan(files, o)
    if any(x["clash"] for x in pl): raise UserError("Two files would get the same name. Add {n} to the pattern.")
    pl = [x for x in pl if x["name"] != x["new"]]; tmp = []; done = []
    for x in pl: guard(Path(x["from"]).parent)
    for i, x in enumerate(pl): t = Path(x["from"]).with_name(f"~tanto{os.getpid()}-{i}.tmp"); os.rename(x["from"], t); tmp.append(t)
    for t, x in zip(tmp, pl): q = Path(x["from"]).with_name(x["new"]); os.rename(t, q); done.append((str(q), x["from"]))
    if done: _undo.append(done)
    return len(done)


def undo():
    if not _undo: raise UserError("Nothing to undo.")
    n = 0
    for a, b in reversed(_undo.pop()):
        if os.path.exists(a) and not os.path.exists(b): shutil.move(a, b); n += 1; d = Path(a).parent; (d != Path(b).parent and not any(d.iterdir()) and d.rmdir())
    return n


# ---------------------------------------------------------------- hash, zip, pdf
def hashes(job, files):
    r = []
    for f in files:
        hs = {a: hashlib.new(a) for a in ("md5", "sha1", "sha256")}; tot = max(1, os.path.getsize(f)); n = 0
        with open(f, "rb") as h:
            while b := h.read(1 << 20): [x.update(b) for x in hs.values()]; n += len(b); job.step(n / tot)
        r.append({"name": Path(f).name, **{k: v.hexdigest() for k, v in hs.items()}})
    return {"hashes": r}


def zip_make(job, files, o):
    if not files: raise UserError("Add files or a folder.")
    out = outpath("Files", o.get("name") or Path(files[0]).stem, ".zip"); it = []
    for f in files: p = Path(f); it += [(q, p.name + "/" + str(q.relative_to(p))) for q in p.rglob("*") if q.is_file()] if p.is_dir() else [(p, p.name)]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=int(o.get("level") or 6), strict_timestamps=False) as z:
        for n, (p, a) in enumerate(it): job.step(n / len(it)); z.write(p, a)
    return [out]


def zip_open(job, files, o):
    if not files: raise UserError("Add an archive.")
    r = []
    for f in files:
        d = outpath("Files", Path(f).stem, ""); d.mkdir()
        try:
            if zipfile.is_zipfile(f):
                with zipfile.ZipFile(f) as z:
                    if sum(i.file_size for i in z.infolist()) > shutil.disk_usage(d).free: raise UserError("There isn't enough disk space to unpack this.")
                    for n, i in enumerate(z.infolist()): job.step(n / max(1, len(z.infolist()))); z.extract(i, d, (o.get("password") or "").encode() or None)
            else:
                q = subprocess.run(["C:/Windows/System32/tar.exe", "-xf", str(f), "-C", str(d)], capture_output=True, text=True, creationflags=NOWIN)
                if q.returncode: raise UserError("Windows can't unpack this archive.")
        except RuntimeError as e: shutil.rmtree(d, True); raise UserError("Wrong or missing password." if "assword" in str(e) else str(e))
        except zipfile.BadZipFile: shutil.rmtree(d, True); raise UserError("That archive is damaged.")
        r.append(d)
    return r


def pages(s, n):
    if not (s or "").strip(): return list(range(n))
    r = []
    for t in s.replace(" ", "").split(","):
        m = re.fullmatch(r"(\d*)(-?)(\d*)", t)
        if not m or not t: raise UserError("Write pages like 1-3, 5, 8-")
        a = int(m[1] or 1); b = int(m[3] or n) if m[2] else a
        if a < 1 or b > n or a > b: raise UserError(f"This PDF has pages 1 to {n}.")
        r += range(a - 1, b)
    return r

def _pdf(f, pw=None):
    from pypdf import PdfReader
    try:
        r = PdfReader(f)
        if r.is_encrypted and not r.decrypt(pw or ""): raise UserError(f"{Path(f).name} needs a password.")
        return r
    except UserError: raise
    except Exception: raise UserError(f"{Path(f).name} isn't a readable PDF.")

_pdfium = threading.Lock()  # the PDF renderer can only do one thing at a time
def pdf_count(path): return {"pages": len(_pdf(path).pages)}
def pdf_thumb(path, page, w=260):
    import io, pypdfium2 as pf
    with _pdfium:
        D = pf.PdfDocument(path)
        try: p = D[int(page)]; a, b = p.get_size(); im = p.render(scale=min(6, max(80, min(1600, int(w))) / max(a, b))).to_pil().convert("RGB")
        finally: D.close()
    f = io.BytesIO(); im.save(f, "JPEG", quality=86); return f.getvalue()

def pdf(job, op, files, o):
    from pypdf import PdfWriter
    if not files: raise UserError("Add a PDF first.")
    w = PdfWriter(); f = files[0]; st = Path(f).stem
    if op == "pdfmerge":
        if len(files) < 2: raise UserError("Add at least two PDFs.")
        for x in files: w.append(_pdf(x))
        nm = st + " merged"
    elif op == "pdfpick":
        r = _pdf(f); [w.add_page(r.pages[i]) for i in pages(o.get("pages"), len(r.pages))]; nm = st + " pages"
    elif op == "pdfpages":
        R = [_pdf(x) for x in files]; P = o.get("order") or []; nm = st + " edited"
        if not P: raise UserError("There are no pages left to save.")
        for k, (a, b, turn) in enumerate(P): job.step(k / len(P)); w.add_page(R[int(a)].pages[int(b)]); turn and w.pages[-1].rotate(int(turn))
    elif op == "pdfturn":
        r = _pdf(f); pk = set(pages(o.get("pages"), len(r.pages))); nm = st + " turned"
        for i, p in enumerate(r.pages): w.add_page(p.rotate(int(o.get("turn") or 90)) if i in pk else p)
    elif op == "pdflock":
        if not o.get("password"): raise UserError("Type a password.")
        [w.add_page(p) for p in _pdf(f).pages]; w.encrypt(o["password"], algorithm="RC4-128" if not _aes() else "AES-256"); nm = st + " locked"
    elif op == "pdfunlock": [w.add_page(p) for p in _pdf(f, o.get("password")).pages]; nm = st + " unlocked"
    elif op == "pdftext":
        r = _pdf(f); t = "\n\n".join((job.step(i / len(r.pages)), p.extract_text() or "")[1] for i, p in enumerate(r.pages))
        p = outpath("Documents", st, ".txt"); p.write_text(t, "utf-8"); job.data = {"text": t[:200000] or "No text in this PDF. It may be a scan: try PDF to images, then Text from picture."}; return [p]
    elif op == "pdfimages":
        import pypdfium2 as pf
        d = outpath("Images", st + " pages", ""); D = pf.PdfDocument(f, password=o.get("password") or None); n = len(D); d.mkdir()
        for i in pages(o.get("pages"), n):
            job.step(i / n)
            with _pdfium: im = D[i].render(scale=float(o.get("dpi") or 150) / 72).to_pil()
            im.save(d / f"page {i+1:03d}.png")
        D.close(); return [d]
    p = outpath("Documents", nm, ".pdf"); w.write(p); return [p]

def _aes():
    try: import cryptography; return True
    except ImportError: return False


# ---------------------------------------------------------------- windows bits
def apps():
    r = {}
    for root, path in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"), (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"), (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")):
        try: k = winreg.OpenKey(root, path)
        except OSError: continue
        for i in range(winreg.QueryInfoKey(k)[0]):
            s = path + "\\" + winreg.EnumKey(k, i); g = lambda n: _reg(root, s, n)
            if not g("DisplayName") or g("SystemComponent") == 1 or not g("UninstallString") or g("ParentKeyName"): continue
            r[g("DisplayName")] = {"name": g("DisplayName"), "by": g("Publisher") or "", "ver": g("DisplayVersion") or "", "size": (g("EstimatedSize") or 0) * 1024, "date": g("InstallDate") or "", "cmd": g("UninstallString")}
    return sorted(r.values(), key=lambda x: -x["size"])

def uninstall(name):
    a = next((x for x in apps() if x["name"] == name), None)
    if not a: raise UserError("That app is no longer installed.")
    subprocess.Popen(a["cmd"].replace("/I{", "/X{"), shell=not a["cmd"].startswith('"')); return True

def startup():
    r = []
    for root, w, p in ((winreg.HKEY_CURRENT_USER, "You", r"Software\Microsoft\Windows\CurrentVersion\Run"), (winreg.HKEY_LOCAL_MACHINE, "Everyone", r"Software\Microsoft\Windows\CurrentVersion\Run"), (winreg.HKEY_LOCAL_MACHINE, "Everyone", r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run")):
        try:
            with winreg.OpenKey(root, p) as k:
                for i in range(winreg.QueryInfoKey(k)[1]):
                    n, v, _ = winreg.EnumValue(k, i); ap = _reg(root, p.replace("\\Run", "\\Explorer\\StartupApproved\\Run" + ("32" if "WOW" in p else "")).replace("WOW6432Node\\", ""), n); r.append({"name": n, "cmd": str(v), "who": w, "on": not (isinstance(ap, bytes) and ap and ap[0] & 1)})
        except OSError: pass
    for d, w in ((os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"), "You"), (os.path.expandvars(r"%PROGRAMDATA%\Microsoft\Windows\Start Menu\Programs\Startup"), "Everyone")):
        if os.path.isdir(d): r += [{"name": Path(f).stem, "cmd": f, "who": w, "on": True} for f in os.listdir(d) if f.lower() != "desktop.ini"]
    return r

def temp_scan(clean=False):
    root = Path(os.environ["TEMP"]); cut = time.time() - 86400; n = s = 0; mine = str(TMP).lower()
    for f, z, m in walk(root):
        if m > cut or f.lower().startswith(mine): continue
        if clean:
            try: os.remove(f)
            except OSError: continue
        n += 1; s += z
    return {"files": n, "size": s, "path": str(root)}

def windows():
    r = []; P = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def cb(h, _):
        if u32.IsWindowVisible(h) and (n := u32.GetWindowTextLengthW(h)):
            c = W.DWORD(); ctypes.windll.dwmapi.DwmGetWindowAttribute(W.HWND(h), 14, ctypes.byref(c), 4); ex = u32.GetWindowLongW(W.HWND(h), -20)
            if not c.value and not ex & 0x80: b = ctypes.create_unicode_buffer(n + 1); u32.GetWindowTextW(W.HWND(h), b, n + 1); pid = W.DWORD(); u32.GetWindowThreadProcessId(W.HWND(h), ctypes.byref(pid)); r.append({"hwnd": h, "title": b.value, "top": bool(ex & 8), "pid": pid.value})
        return True
    u32.EnumWindows(P(cb), 0)
    for w in r:
        try: w["app"] = psutil.Process(w["pid"]).name()
        except psutil.Error: w["app"] = ""
    return [w for w in r if w["title"] != "Program Manager"]

def pin_window(h, on):
    if not u32.SetWindowPos(W.HWND(int(h)), W.HWND(-1 if on else -2), 0, 0, 0, 0, 3 | 0x10): raise UserError("Windows refused. That app may be running as administrator.")
    return True

def opacity(h, pct):
    h = W.HWND(int(h)); ex = u32.GetWindowLongW(h, -20); u32.SetWindowLongW(h, -20, ex | 0x80000)
    if not u32.SetLayeredWindowAttributes(h, 0, int(max(20, min(100, float(pct))) * 2.55), 2): raise UserError("That window can't be made see-through.")
    return True

# display gamma ------------------------------------------------------
_gamma0 = None
def _screens():
    """One drawing context per connected display: the combined desktop one refuses colour changes when there are several."""
    class D(ctypes.Structure): _fields_ = [("cb", W.DWORD), ("name", ctypes.c_wchar * 32), ("text", ctypes.c_wchar * 128), ("flags", W.DWORD), ("id", ctypes.c_wchar * 128), ("key", ctypes.c_wchar * 128)]
    g = ctypes.windll.gdi32; g.CreateDCW.restype = ctypes.c_void_p; i, r = 0, {}
    while True:
        d = D(); d.cb = ctypes.sizeof(D)
        if not u32.EnumDisplayDevicesW(None, i, ctypes.byref(d), 0): return r
        i += 1
        if d.flags & 1 and (h := g.CreateDCW("DISPLAY", d.name, None, None)): r[d.name] = ctypes.c_void_p(h)

def gamma(g=1.0, bright=0, warm=0, reset=False):
    global _gamma0
    api = ctypes.windll.gdi32; R = (ctypes.c_ushort * 256) * 3; _gamma0 = _gamma0 or {}; done = 0; dcs = _screens()
    try:
        for n, dc in dcs.items():
            if n not in _gamma0:
                r = R()
                if reset or not api.GetDeviceGammaRamp(dc, r): continue
                _gamma0[n] = r
            if reset: done += bool(api.SetDeviceGammaRamp(dc, _gamma0[n])); continue
            v, b, k = max(.6, min(1.8, float(g))), max(-20, min(20, float(bright))) / 100, max(0, min(100, float(warm))) / 100; r = R()
            for c, m in enumerate((1, 1 - .18 * k, 1 - .42 * k)):
                for i in range(256): r[c][i] = int(max(0, min(1, (i / 255) ** (1 / v) * m + b * (i / 255) ** .5)) * 65535)
            done += bool(api.SetDeviceGammaRamp(dc, r))
    finally:
        for dc in dcs.values(): api.DeleteDC(dc)
    if reset and not _gamma0: return True
    if not _gamma0: raise UserError("Your displays don't let apps change their colour.")
    if not done: raise UserError("Windows refused that setting. Turn off HDR or try a smaller change.")
    return True

# keep awake / power -------------------------------------------------
_awake = threading.Event(); _awake_t = None
def awake(on, screen=True):
    global _awake_t
    _awake.clear()
    if _awake_t: _awake_t.join(1); _awake_t = None
    if on:
        _awake.set()
        def run():
            k32.SetThreadExecutionState(0x80000001 | (2 if screen else 0))
            while _awake.is_set(): time.sleep(.3)
            k32.SetThreadExecutionState(0x80000000)
        _awake_t = threading.Thread(target=run, daemon=True); _awake_t.start()
    return bool(on)

_power = {"at": 0, "what": None}
def power(what, mins):
    _power.update(at=time.time() + float(mins) * 60, what=what); mark = _power["at"]
    def go():
        while _power["at"] == mark:
            left = mark - time.time()
            if left <= 0:
                _power.update(at=0, what=None); emit("toast", text="Doing it now")
                {"shutdown": lambda: subprocess.run(["shutdown", "/s", "/t", "15"], creationflags=NOWIN), "restart": lambda: subprocess.run(["shutdown", "/r", "/t", "15"], creationflags=NOWIN), "sleep": lambda: ctypes.windll.powrprof.SetSuspendState(0, 0, 0), "lock": u32.LockWorkStation}[what](); return
            if 59 < left < 60.6: emit("toast", text=f"{what.title()} in one minute"); time.sleep(1.2)
            time.sleep(.5)
    if what not in ("shutdown", "restart", "sleep", "lock"): raise UserError("Pick an action.")
    threading.Thread(target=go, daemon=True).start(); return dict(_power)
def power_state(): return dict(_power)
def power_cancel(): _power.update(at=0, what=None); subprocess.run(["shutdown", "/a"], capture_output=True, creationflags=NOWIN); return True

# clipboard ----------------------------------------------------------
u32.GetClipboardData.restype = ctypes.c_void_p; u32.SetClipboardData.argtypes = [W.UINT, ctypes.c_void_p]; k32.GlobalLock.restype = ctypes.c_void_p; k32.GlobalLock.argtypes = k32.GlobalUnlock.argtypes = k32.GlobalSize.argtypes = [ctypes.c_void_p]; k32.GlobalAlloc.restype = ctypes.c_void_p; k32.GlobalAlloc.argtypes = [W.UINT, ctypes.c_size_t]; k32.GlobalSize.restype = ctypes.c_size_t
def _clip(fn):
    for _ in range(12):
        if u32.OpenClipboard(None):
            try: return fn()
            finally: u32.CloseClipboard()
        time.sleep(.03)
    raise UserError("Another app is holding the clipboard. Try again.")
def clip_text():
    def f():
        h = u32.GetClipboardData(13)
        if not h: return None
        p = k32.GlobalLock(h)
        try: return ctypes.wstring_at(p)
        finally: k32.GlobalUnlock(h)
    return _clip(f)
def _put(fmt, data): h = k32.GlobalAlloc(2, len(data)); ctypes.memmove(k32.GlobalLock(h), data, len(data)); k32.GlobalUnlock(h); u32.SetClipboardData(fmt, h)
def clip_set(t): _clip(lambda: (u32.EmptyClipboard(), _put(13, (t + "\0").encode("utf-16le")))); return True
def clip_files(paths):
    import struct
    d = struct.pack("<IiiII", 20, 0, 0, 0, 1) + ("\0".join(str(Path(p)) for p in paths) + "\0\0").encode("utf-16le"); _clip(lambda: (u32.EmptyClipboard(), _put(15, d))); return True
def clip_image(im):
    import io
    b = io.BytesIO(); im.convert("RGB").save(b, "BMP"); png = io.BytesIO(); im.save(png, "PNG"); _clip(lambda: (u32.EmptyClipboard(), _put(8, b.getvalue()[14:]), _put(u32.RegisterClipboardFormatW("PNG"), png.getvalue()))); return True

history, _hist_on = [], threading.Event()
def clip_watch(on):
    if not on: _hist_on.clear(); return False
    if not _hist_on.is_set():
        _hist_on.set()
        def run():
            last = u32.GetClipboardSequenceNumber()
            while _hist_on.wait(0):
                n = u32.GetClipboardSequenceNumber()
                if n != last:
                    last = n; time.sleep(.05)
                    # password managers mark secrets with this format: respect it
                    if u32.IsClipboardFormatAvailable(u32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")): continue
                    try: t = clip_text()
                    except UserError: continue
                    if t and t.strip() and (not history or history[0]["text"] != t): history[:] = [{"text": t[:100000], "time": time.time()}] + [h for h in history if h["text"] != t][:199]; emit("clip")
                time.sleep(.35)
        threading.Thread(target=run, daemon=True).start()
    return True
def clip_history(): return {"on": _hist_on.is_set(), "items": [{**h, "text": h["text"][:4000]} for h in history]}
