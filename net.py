"""Downloads, phone sharing, lookups."""
import html, http.client, http.server, io, json, os, re, secrets, shutil, socket, ssl, struct, subprocess, threading, time, urllib.parse, urllib.request
from pathlib import Path
from core import *
from core import NOWIN

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Bluejay"}
def get(url, timeout=12, headers=None, **kw):
    try: return urllib.request.urlopen(urllib.request.Request(url, headers={**UA, **(headers or {})}, **kw), timeout=timeout)
    except urllib.error.HTTPError as e: raise UserError(f"The service answered with error {e.code}. Try again later.")
    except (OSError, ValueError): raise UserError("Couldn't reach the service. Check your connection.")
def getj(url, headers=None, **kw): return json.loads(get(url, headers=headers, **kw).read())
Q = urllib.parse.quote


# ---------------------------------------------------------------- downloads
def download(job, o):
    import yt_dlp
    url, kind = (o.get("url") or "").strip(), o["kind"]
    if not re.match(r"https?://", url): raise UserError("Paste a full link that starts with https://")
    d = outdir("Downloads"); got = []
    def hook(s):
        job.step(); t = s.get("total_bytes") or s.get("total_bytes_estimate")
        if s["status"] == "downloading": job.step((s.get("downloaded_bytes") or 0) / t if t else None, f"{(s.get('speed') or 0)/1e6:.1f} MB/s" if s.get("speed") else None)
        elif s["status"] == "finished": job.step(.99, "Finishing")
    class Log:
        debug = info = warning = staticmethod(lambda m: None)
        error = staticmethod(lambda m: None)
    y = {"outtmpl": str(d / "%(title).120B [%(id)s].%(ext)s"), "progress_hooks": [hook], "logger": Log, "noplaylist": not o.get("playlist"), "windowsfilenames": True, "ffmpeg_location": str(Path(FFMPEG).resolve().parent) if FFMPEG else None, "postprocessor_hooks": [lambda s: job.step(None, "Converting")], "overwrites": True, "retries": 3, "noprogress": True, "color": "never"}
    if o.get("playlist"): y["playlistend"] = 50
    if kind == "video": h = int(o.get("height") or 1080); y.update(format=f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/bv*[height<={h}]+ba/b[height<={h}]/b", merge_output_format="mp4")
    elif kind == "audio": f = o.get("format") or "mp3"; y.update(format="ba/b", postprocessors=[{"key": "FFmpegExtractAudio", "preferredcodec": f, "preferredquality": "0"}, {"key": "FFmpegMetadata"}], outtmpl=y["outtmpl"])
    elif kind == "thumb": y.update(skip_download=True, writethumbnail=True, postprocessors=[{"key": "FFmpegThumbnailsConvertor", "format": "png", "when": "before_dl"}])
    elif kind == "subs": y.update(skip_download=True, writesubtitles=True, writeautomaticsub=True, subtitleslangs=[o.get("lang") or "en"], subtitlesformat="srt/vtt/best", postprocessors=[{"key": "FFmpegSubtitlesConvertor", "format": "srt", "when": "before_dl"}])
    before = {p: p.stat().st_mtime for p in d.iterdir()}
    try:
        with yt_dlp.YoutubeDL(y) as Y:
            i = Y.extract_info(url, download=True); job.title = (i or {}).get("title") or job.title
    except yt_dlp.utils.DownloadError as e:
        if job.cancelled.is_set(): raise Cancelled()
        m = re.sub(r"\x1b\[[\d;]*m|ERROR:\s*|\[[^\]]+\]\s*[\w-]+:\s*", "", str(e)); raise UserError(m.split("; please report")[0][:300])
    got = [p for p in d.iterdir() if p.suffix not in (".part", ".ytdl") and (p not in before or p.stat().st_mtime > before[p])]
    if not got: raise UserError("There are no subtitles in that language." if kind == "subs" else "Nothing was downloaded.")
    return got


# ---------------------------------------------------------------- phone
def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try: s.connect(("10.255.255.255", 1)); return s.getsockname()[0]
    except OSError: return "127.0.0.1"
    finally: s.close()

PHONE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1,user-scalable=no"><title>Bluejay</title><style>*{box-sizing:border-box;margin:0;font-family:system-ui,sans-serif}body{background:#000;color:#fff;min-height:100dvh;padding:20px 16px;display:flex;flex-direction:column;gap:14px}h1{font-size:28px;letter-spacing:-.02em}button,.b{display:block;width:100%;padding:18px;border:0;border-radius:6px;background:#1f4bff;color:#fff;font-size:17px;font-weight:600;text-align:center}.w{background:#fff;color:#000}.g{background:#0b1430}textarea{width:100%;height:84px;border-radius:6px;border:1px solid #28407f;background:#050b1c;color:#fff;font-size:16px;padding:12px}a{color:#9dbbff;display:block;padding:14px 0;border-bottom:1px solid #14204a;text-decoration:none;word-break:break-all}#p{height:6px;background:#0b1430;border-radius:3px;overflow:hidden}#p i{display:block;height:100%;width:0;background:#fff}#t{flex:1;min-height:52dvh;border-radius:10px;background:#050b1c;border:1px solid #28407f;touch-action:none;display:grid;place-items:center;color:#7f9be0}.r{display:grid;grid-template-columns:1fr 1fr;gap:10px}</style>__BODY__"""
SHARE = """<h1>Send to PC</h1><input type=file id=f multiple hidden><button onclick=f.click()>Choose files</button><div id=p><i></i></div><p id=s></p><textarea id=x placeholder="Type or paste text"></textarea><div class=r><button class=w onclick=st()>Send text</button><button class=g onclick=gt()>Get PC clipboard</button></div><h1>From PC</h1><div id=l></div><script>const K=location.pathname.split('/')[1],$=i=>document.getElementById(i),U=p=>'/'+K+p;f.onchange=async()=>{for(const q of f.files)await new Promise(r=>{const h=new XMLHttpRequest;h.open('POST',U('/up?n='+encodeURIComponent(q.name)));h.upload.onprogress=e=>{p.firstChild.style.width=e.loaded/e.total*100+'%';s.textContent='Sending '+q.name};h.onloadend=()=>{s.textContent=h.status==200?'Sent '+q.name:'Failed: '+q.name;r()};h.send(q)});f.value=''};async function st(){const r=await fetch(U('/text'),{method:'POST',body:x.value});s.textContent=r.ok?'Text is on the PC clipboard':'Failed'}async function gt(){x.value=await(await fetch(U('/clip'))).text()}async function li(){try{const j=await(await fetch(U('/list'))).json();l.replaceChildren(...(j.length?j.map((n,i)=>{const a=document.createElement('a');a.href=U('/get/'+i);a.textContent=n;a.download=n;return a}):[document.createTextNode('Nothing shared yet.')]))}catch{}}li();setInterval(li,3000)</script>"""
PAD = """<h1>Touchpad</h1><div id=t>Drag to move, tap to click, two fingers to scroll</div><div class=r><button onclick="z('c',1)">Left</button><button class=g onclick="z('c',2)">Right</button></div><div class=r><button class=g onclick="z('k','VOLDOWN')">Volume −</button><button class=g onclick="z('k','VOLUP')">Volume +</button><button class=g onclick="z('k','PREV')">Previous</button><button class=w onclick="z('k','PLAY')">Play / pause</button></div><textarea id=x placeholder="Type here, then send to PC"></textarea><button class=w onclick="z('t',x.value);x.value=''">Type it</button><script>const K=location.pathname.split('/')[1];let dx=0,dy=0,sc=0,L,n=0,mv=0,T=0,busy=0;const z=(a,b,c)=>fetch('/'+K+'/in',{method:'POST',body:JSON.stringify([a,b,c])});t.ontouchstart=e=>{L=[...e.touches].map(q=>[q.clientX,q.clientY]);n=Math.max(n,e.touches.length);if(e.touches.length==1){mv=0;T=Date.now();n=1}};t.ontouchmove=e=>{e.preventDefault();const q=e.touches[0],x=q.clientX-L[0][0],y=q.clientY-L[0][1];L=[...e.touches].map(q=>[q.clientX,q.clientY]);mv+=Math.abs(x)+Math.abs(y);if(e.touches.length>1)sc+=y;else{const g=1.4+Math.min(2,Math.hypot(x,y)/12);dx+=x*g;dy+=y*g}};t.ontouchend=e=>{if(!e.touches.length&&mv<8&&Date.now()-T<350)z('c',n>1?2:1)};setInterval(async()=>{if(busy)return;busy=1;try{if(Math.abs(dx)+Math.abs(dy)>=1){const a=Math.round(dx),b=Math.round(dy);dx-=a;dy-=b;await z('m',a,b)}if(Math.abs(sc)>=2){const s=sc;sc=0;await z('s',Math.round(s*4))}}catch{}busy=0},16)</script>"""
SPK = """<h1>Phone speaker</h1><p id=s>Tap play to hear your PC here.</p><button id=b onclick=go()>Play</button><p style="color:#7f9be0">Expect a delay of a second or two. If it drifts, stop and play again.</p><script>const K=location.pathname.split('/')[1],$=i=>document.getElementById(i);let a;function go(){if(a){a.pause();a.removeAttribute('src');a.load();a=null;$('b').textContent='Play';$('s').textContent='Stopped.';return}a=new Audio('/'+K+'/audio?'+Date.now());$('b').textContent='Stop';$('s').textContent='Connecting';a.onplaying=()=>$('s').textContent='Playing your PC’s sound.';a.onerror=()=>{if(a){a=null;$('b').textContent='Play';$('s').textContent='The connection dropped. Tap play to try again.'}};a.play().catch(()=>{})}</script>"""
SCR = """<style>body{padding:0;gap:0}#v{width:100%;flex:1;min-height:0;object-fit:contain;background:#000}.r{padding:10px;grid-template-columns:1fr 1fr 1fr}body{height:100dvh}</style><img id=v alt="PC screen"><div class=r><button class=g onclick="m=m%__N__+1">Next screen</button><button class=g onclick="w=w>1300?960:1920;this.textContent=w>1300?'Smoother':'Sharper'">Sharper</button><button onclick="document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen?.()">Full screen</button></div><script>const K=location.pathname.split('/')[1],v=document.getElementById('v');let m=1,w=960,u;(async()=>{for(;;){try{if(document.hidden)throw 0;const r=await fetch('/'+K+'/frame?m='+m+'&w='+w);if(!r.ok)throw 0;const n=URL.createObjectURL(await r.blob());v.src=n;await v.decode().catch(()=>{});u&&URL.revokeObjectURL(u);u=n;await new Promise(r=>setTimeout(r,25))}catch{await new Promise(r=>setTimeout(r,700))}}})()</script>"""
KEYS = {"VOLUP": 0xAF, "VOLDOWN": 0xAE, "PLAY": 0xB3, "NEXT": 0xB0, "PREV": 0xB1, "MUTE": 0xAD}

def screens():
    import capture as c
    return len(c.monitors()) - 1

class Phone:
    def __init__(self): self.srv = {}; self.files = []
    def state(self): return {m: {"url": s["url"]} for m, s in self.srv.items()} | {"files": [str(f) for f in self.files]}
    def share(self, paths): self.files += [Path(p) for p in paths if Path(p).is_file() and Path(p) not in self.files]; return self.state()
    def unshare(self): self.files.clear(); return self.state()
    def stop(self, m):
        s = self.srv.pop(m, None)
        if s: s["h"].shutdown(); s["h"].server_close()
        return self.state()
    def audio(self, s, tok):
        """Streams PC sound as MP3 until the phone hangs up or the speaker is turned off."""
        import capture as c, subprocess
        need_ffmpeg(); f = c.Feeder(True, False)
        if not f.src: f.close(); return s.out("No PC sound to share", code=503)
        p = subprocess.Popen([FFMPEG, "-hide_banner", "-loglevel", "error", *c.PCM, "-c:a", "libmp3lame", "-b:a", "192k", "-flush_packets", "1", "-f", "mp3", "pipe:1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NOWIN, bufsize=0)
        threading.Thread(target=f.run, args=(p.stdin,), daemon=True).start(); s.close_connection = True
        try:
            s.send_response(200); s.send_header("Content-Type", "audio/mpeg"); s.send_header("Cache-Control", "no-store"); s.send_header("Connection", "close"); s.end_headers()
            while self.srv.get("spk", {}).get("tok") == tok and (b := p.stdout.read(4096)): s.wfile.write(b); s.wfile.flush()
        except OSError: pass
        finally: f.stop.set(); p.kill()
    def start(self, m):
        if m not in ("share", "pad", "spk", "scr"): raise UserError("Unknown phone tool.")
        if m in self.srv: return self.state()
        tok, me = secrets.token_urlsafe(9), self; ip = lan_ip()
        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"; log_message = lambda *a: None; timeout = 60
            def out(s, b, ct="text/plain; charset=utf-8", code=200): b = b.encode() if isinstance(b, str) else b; s.send_response(code); s.send_header("Content-Type", ct); s.send_header("Content-Length", str(len(b))); s.send_header("Cache-Control", "no-store"); s.end_headers(); s.wfile.write(b)
            def route(s):
                p = s.path.split("?")[0].split("/", 2)
                if len(p) < 2 or not secrets.compare_digest(p[1].encode(), tok.encode()): s.close_connection = True; s.out("Not found", code=404); return None
                return p[2] if len(p) > 2 else ""
            def do_GET(s):
                r = s.route()
                if r is None: return
                if r == "": return s.out(PHONE.replace("__BODY__", {"share": SHARE, "pad": PAD, "spk": SPK, "scr": SCR}[m].replace("__N__", str(screens()))), "text/html; charset=utf-8")
                if m == "spk" and r == "audio": return me.audio(s, tok)
                if m == "scr" and r == "frame":
                    import capture as c
                    q = urllib.parse.parse_qs(s.path.partition("?")[2]); im = c.grab(max(1, min(screens(), int(q.get("m", ["1"])[0])))).convert("RGB"); w = max(320, min(1920, int(q.get("w", ["960"])[0]))); b = io.BytesIO()
                    if im.width > w: im = im.resize((w, im.height * w // im.width), 2)
                    im.save(b, "JPEG", quality=70); return s.out(b.getvalue(), "image/jpeg")
                if m != "share": return s.out("Not found", code=404)
                if r == "list": return s.out(json.dumps([f.name for f in me.files]), "application/json")
                if r == "clip": import system; return s.out(system.clip_text() or "")
                if r.startswith("get/"):
                    try: f = me.files[int(r[4:])]; n = f.stat().st_size; h = open(f, "rb")
                    except (IndexError, ValueError, OSError): return s.out("Gone", code=404)
                    with h: s.send_response(200); s.send_header("Content-Type", "application/octet-stream"); s.send_header("Content-Length", str(n)); s.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + Q(f.name)); s.end_headers(); shutil.copyfileobj(h, s.wfile, 1 << 20)
                    return
                s.out("Not found", code=404)
            def do_POST(s):
                r = s.route()
                if r is None: return
                n = int(s.headers.get("Content-Length") or 0)
                if m == "share" and r == "up":
                    nm = Path(urllib.parse.parse_qs(s.path.partition("?")[2]).get("n", ["file"])[0].replace("\\", "/")).name or "file"; p = outpath("From phone", Path(nm).stem, Path(nm).suffix); left = n
                    with open(p, "wb") as f:
                        while left > 0 and (b := s.rfile.read(min(left, 1 << 20))): f.write(b); left -= len(b)
                    if left: p.unlink(); return
                    s.out("ok"); start_job("phone", "From phone: " + nm, lambda j: [p]); return
                if n > 2_000_000: s.close_connection = True; return s.out("Too big", code=413)
                b = s.rfile.read(n).decode("utf-8", "replace")
                if m == "share" and r == "text": import system; system.clip_set(b); emit("toast", text="Text from phone copied"); return s.out("ok")
                if m == "pad" and r == "in":
                    import capture as c
                    try:
                        a, x, y = (json.loads(b) + [None, None])[:3]
                        if a == "m": c.mouse(1, x, y)
                        elif a == "c": f = {1: (2, 4), 2: (8, 16)}[x]; c.mouse(f[0]); c.mouse(f[1])
                        elif a == "s": c.mouse(0x800, data=max(-600, min(600, x)))
                        elif a == "k": c.key(KEYS[x]); c.key(KEYS[x], True)
                        elif a == "t": c.type_text(str(x)[:2000])
                    except (ValueError, KeyError, TypeError): return s.out("bad", code=400)
                    return s.out("ok")
                s.out("Not found", code=404)
        h = http.server.ThreadingHTTPServer((ip, 0), H); h.daemon_threads = True; threading.Thread(target=h.serve_forever, daemon=True).start(); self.srv[m] = {"h": h, "tok": tok, "url": f"http://{ip}:{h.server_port}/{tok}"}; return self.state()
phone = Phone()


def qr_svg(text, dark="#000", light="#fff", ec="m"):
    import segno
    if not text: raise UserError("Type something to encode.")
    try: q = segno.make(text, error=ec, micro=False)
    except segno.DataOverflowError: raise UserError("That's too long for a QR code.")
    b = io.BytesIO(); q.save(b, kind="svg", dark=dark, light=light, border=3, scale=8, xmldecl=False); return b.getvalue().decode()
def qr_file(o):
    import segno
    k = o.get("format") or "png"; p = outpath("Images", "qr " + stamp(), "." + k); segno.make(o["text"], error=o.get("ec") or "m", micro=False).save(str(p), scale=20, border=3, dark=o.get("dark") or "#000", light=None if o.get("clear") else o.get("light") or "#fff"); return p


# ---------------------------------------------------------------- lookups
def translate(text, to="en", frm="Autodetect"):
    text = (text or "").strip()
    if not text: raise UserError("Type something to translate.")
    if len(text) > 4000: raise UserError("Keep it under 4,000 characters.")
    parts, cur = [], ""
    for s in re.split(r"(?<=[.!?\n])", text):
        while len(s.encode()) > 450: parts += [cur] if cur else []; cur = ""; parts.append(s[:200]); s = s[200:]
        if len((cur + s).encode()) > 450: parts.append(cur); cur = s
        else: cur += s
    out, src = [], frm
    for p in [*parts, cur]:
        if not p.strip(): out.append(p); continue
        j = getj(f"https://api.mymemory.translated.net/get?q={Q(p.strip())}&langpair={Q(frm + '|' + to)}"); r = j.get("responseData") or {}; t = r.get("translatedText") or ""
        if str(j.get("responseStatus")) != "200":
            if "DISTINCT" in str(j.get("responseDetails")): t = p.strip()
            else: raise UserError("The translation service said no: " + str(j.get("responseDetails"))[:160])
        src = r.get("detectedLanguage") or src; out.append(html.unescape(t) + ("\n" if p.endswith("\n") else " "))
    return {"text": "".join(out).strip(), "from": src}

def ping(host, n=6):
    host = re.sub(r"^https?://", "", (host or "").strip()).split("/")[0]
    if not re.fullmatch(r"[\w.\-:]+", host) or host.startswith("-"): raise UserError("Type a site or an IP address, like google.com")
    r = subprocess.run(["ping", "-n", "1", "-w", "1500", host], capture_output=True, text=True, errors="replace", creationflags=NOWIN).stdout; m = re.search(r"[=<]\s*(\d+)\s*ms", r); return {"ms": int(m[1]) if m else None, "ip": (re.search(r"\[([^\]]+)\]", r) or [0, host])[1]}

def site(url):
    url = url.strip(); url = url if "://" in url else "https://" + url; t = time.perf_counter()
    try: r = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=12)
    except urllib.error.HTTPError as e: r = e
    except (OSError, ValueError, http.client.HTTPException) as e: return {"up": False, "why": str(getattr(e, "reason", e))[:200]}
    ms = (time.perf_counter() - t) * 1000; b = r.read(400000); ti = re.search(rb"<title[^>]*>(.*?)</title>", b, re.S | re.I); u = urllib.parse.urlparse(r.geturl()); cert = None
    if u.scheme == "https":
        try:
            with ssl.create_default_context().wrap_socket(socket.create_connection((u.hostname, u.port or 443), 6), server_hostname=u.hostname) as s: c = s.getpeercert(); cert = {"until": c["notAfter"], "days": int((ssl.cert_time_to_seconds(c["notAfter"]) - time.time()) / 86400), "by": dict(x[0] for x in c["issuer"]).get("organizationName")}
        except OSError: pass
    return {"up": r.status < 500, "status": r.status, "ms": round(ms), "final": r.geturl(), "title": html.unescape(ti[1].decode("utf-8", "replace")).strip()[:200] if ti else "", "cert": cert, "headers": dict(r.headers.items())}

def dns(name):
    r = {}
    for t in ("A", "AAAA", "CNAME", "MX", "NS", "TXT"):
        a = getj(f"https://cloudflare-dns.com/dns-query?name={Q(name.strip())}&type={t}", headers={"Accept": "application/dns-json"}).get("Answer") or []; w = {"A": 1, "AAAA": 28, "CNAME": 5, "MX": 15, "NS": 2, "TXT": 16}[t]; r[t] = [x["data"] for x in a if x["type"] == w]
    return r

def netinfo(public=False):
    import psutil
    a = psutil.net_if_addrs(); s = psutil.net_if_stats(); r = [{"name": n, "ip": next((x.address for x in v if x.family == socket.AF_INET), None), "mac": next((x.address for x in v if x.family == psutil.AF_LINK), None), "speed": s[n].speed} for n, v in a.items() if n in s and s[n].isup]; o = {"host": socket.gethostname(), "lan": lan_ip(), "nics": [x for x in r if x["ip"] and x["ip"] != "127.0.0.1"]}
    if public: t = dict(l.split("=", 1) for l in get("https://www.cloudflare.com/cdn-cgi/trace").read().decode().splitlines() if "=" in l); o["public"] = {"ip": t.get("ip"), "country": t.get("loc"), "edge": t.get("colo")}
    return o

def speedtest(job, o):
    ps = []
    for _ in range(6): t = time.perf_counter(); get("https://speed.cloudflare.com/__down?bytes=0").read(); ps.append((time.perf_counter() - t) * 1000); job.step(.05, "Checking latency")
    res = {"ping": round(min(ps)), "jitter": round(sum(abs(a - b) for a, b in zip(ps, ps[1:])) / 5, 1)}; T = 7
    def phase(fn, lo, key):
        n = [0]; stop = time.perf_counter() + T; L = threading.Lock(); err = []
        def w():
            while time.perf_counter() < stop and not job.cancelled.is_set():
                try: fn(n, L, stop)
                except Exception as e: err.append(e); time.sleep(.3)
        th = [threading.Thread(target=w, daemon=True) for _ in range(6)]; [t.start() for t in th]; t0 = t1 = time.perf_counter(); b0 = b1 = 0; base = None
        while (now := time.perf_counter()) < stop:
            time.sleep(.2); e = now - t0
            if e > 1.5 and base is None: base = (now, n[0])
            if now > t1 + .5: res["live"] = round((n[0] - b1) * 8 / (now - t1) / 1e6, 1); b1, t1 = n[0], now; job.data = {**res, "phase": key}
            job.step(lo + .45 * e / T, "Downloading" if key == "down" else "Uploading")
        if not n[0]: raise UserError("Couldn't reach the speed server.")
        b = base or (t0, 0); res[key] = round((n[0] - b[1]) * 8 / (time.perf_counter() - b[0]) / 1e6, 1)
    def dl(n, L, stop):
        with get("https://speed.cloudflare.com/__down?bytes=25000000") as r:
            while time.perf_counter() < stop and (b := r.read(65536)):
                with L: n[0] += len(b)
    blob = os.urandom(1_000_000)
    def ul(n, L, stop):
        get("https://speed.cloudflare.com/__up", data=blob, timeout=15).read()
        with L: n[0] += len(blob)
    phase(dl, .08, "down"); phase(ul, .54, "up"); res.pop("live", None); return res

def currency(): j = getj("https://api.frankfurter.dev/v1/latest?base=USD"); return {"date": j["date"], "rates": {"USD": 1, **j["rates"]}}
def weather(place):
    g = getj(f"https://geocoding-api.open-meteo.com/v1/search?name={Q(place.strip())}&count=1").get("results")
    if not g: raise UserError("No town found with that name.")
    g = g[0]; j = getj(f"https://api.open-meteo.com/v1/forecast?latitude={g['latitude']}&longitude={g['longitude']}&current=temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code&hourly=temperature_2m,precipitation_probability&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max&timezone=auto&forecast_days=7"); return {"place": ", ".join(x for x in (g["name"], g.get("admin1"), g.get("country")) if x), **{k: j[k] for k in ("current", "hourly", "daily", "timezone")}}
