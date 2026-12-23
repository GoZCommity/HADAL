"""The clip editor, automatic captions, and one-frame previews for video tools."""
import hashlib, io, os, re, shutil, subprocess, textwrap, threading, uuid
from pathlib import Path
from core import *
from core import FFMPEG, NOWIN, Job
import core, media, net
from media import AAC, X264, atempo, col, op, pos, textfile

SHAPES = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350)}
MOVES = {"fade", "fadeblack", "dissolve", "slideleft", "slideup", "wipeleft", "circleopen", "pixelize", "zoomin", "smoothleft"}
IMG = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".avif"}

def shape(i, w, h, fill):
    """No backdrop is needed behind something that already fills the frame, and leaving it out is far quicker."""
    return "crop" if i.get("w") and i.get("h") and abs(i["w"] / i["h"] / (w / h) - 1) < .012 else fill

def fit(w, h, fill, tag):
    """Scales anything into w x h; the empty space is blurred, cropped away or black."""
    if fill == "crop": return f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    if fill == "black": return f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:-1:-1"
    s, t = w // 8 * 2, h // 8 * 2
    return (f"split[{tag}a][{tag}b];[{tag}a]scale={s}:{t}:force_original_aspect_ratio=increase,crop={s}:{t},boxblur=12:2,eq=brightness=-0.12,scale={w}:{h}[{tag}c];"
            f"[{tag}b]scale={w}:{h}:force_original_aspect_ratio=decrease[{tag}d];[{tag}c][{tag}d]overlay=(W-w)/2:(H-h)/2")


@op("studio", each=False)
def studio(job, files, o):
    clips = o.get("clips") or [{"file": i} for i in range(len(files))]
    if not clips: raise UserError("Add a video or picture first.")
    w, h = SHAPES.get(o.get("ratio"), SHAPES["16:9"]); s = {720: 2 / 3, 1080: 1, 1440: 4 / 3, 2160: 2}.get(int(o.get("size") or 1080), 1); w, h = round(w * s / 2) * 2, round(h * s / 2) * 2
    fps = 60 if int(o.get("fps") or 30) == 60 else 30; cache, segs = {}, []
    for c in clips:
        f = files[int(c["file"])]; still = Path(f).suffix.lower() in IMG
        if f not in cache: cache[f] = {"video": True, "audio": False, "duration": 0} if still else probe(f)
        i = cache[f]
        if not i["video"]: raise UserError(f"{Path(f).name} has no picture. Add sounds as music instead.")
        sp = 1 if still else min(8, max(.25, float(c.get("speed") or 1))); a = 0 if still else max(0, float(c.get("start") or 0)); b = float(c.get("end") or (3 if still else i["duration"]))
        if not still: b = min(b, i["duration"] or b)
        d = max(1, round((b - a) / sp * fps)) / fps
        if b - a < .05: raise UserError("One of the clips is empty. Make it a little longer.")
        segs.append((f, i, still, a, b, sp, d, max(0, min(3, float(c["volume"] if c.get("volume") is not None else 1)))))
    total = sum(x[6] for x in segs); done = 0
    for k, (f, i, still, a, b, sp, d, vol) in enumerate(segs):
        job.step(note=f"Clip {k + 1} of {len(segs)}")
        src = ["-loop", 1, "-framerate", fps, "-t", d + 1, "-i", f] if still else ["-ss", a, "-t", b - a, "-i", f]
        g = f"[0:v:0]setpts=(PTS-STARTPTS)/{sp},{fit(w, h, shape(i, w, h, o.get('fill') or 'blur'), 'f')},setsar=1,fps={fps},tpad=stop_mode=clone:stop_duration=2,format=yuv420p[v];"
        g += (f"[0:a:0]asetpts=PTS-STARTPTS,{atempo(sp)},volume={vol},aresample=48000,aformat=channel_layouts=stereo,apad[a]" if i["audio"] and vol > 0 else "anullsrc=r=48000:cl=stereo[a]")
        ff(job, [*src, "-filter_complex", g, "-map", "[v]", "-map", "[a]", "-t", f"{d:.5f}", "-c:v", "libx264", "-preset", "ultrafast", "-crf", 12, "-c:a", "pcm_s16le", job.tmp / f"s{k}.mkv"], d, .6 * done / total, .6 * (done + d) / total); done += d
    job.step(note="Putting it together"); D = [x[6] for x in segs]; n = len(segs); mv = o.get("move") if o.get("move") in MOVES else None
    t = min([float(o.get("tsec") or .5)] + [x / 2 for x in D]); t = max(1, round(t * fps)) / fps; args = [y for k in range(n) for y in ("-i", f"s{k}.mkv")]; g = ""
    if mv and n > 1:
        v, a, at = "0:v", "0:a", D[0]
        for k in range(1, n): g += f"[{v}][{k}:v]xfade=transition={mv}:duration={t:.5f}:offset={at - t:.5f}[x{k}];[{a}][{k}:a]acrossfade=d={t:.5f}:c1=tri:c2=tri[y{k}];"; v, a, at = f"x{k}", f"y{k}", at + D[k] - t
        dur = at
    else: g += "".join(f"[{k}:v][{k}:a]" for k in range(n)) + f"concat=n={n}:v=1:a=1[x][y];"; v, a, dur = "x", "y", sum(D)
    vf = []
    for k, x in enumerate(o.get("titles") or []):
        if not str(x.get("text") or "").strip(): continue
        px = round(h * float(x.get("size") or 7) / 100 * (.62 if h > w else 1)); lines = "\n".join(textwrap.fill(l, max(4, int(w * .92 / (px * .56)))) for l in str(x["text"]).splitlines())
        p, q = max(0, float(x.get("from") or 0)), min(dur, float(x.get("to") or dur)); X, Y = pos(x.get("pos") or "bc", True); Y = Y.replace("24", str(round(h * .06))); X = X.replace("24", str(round(w * .04))); fa = min(.25, max(.01, (q - p) / 3))
        if q <= p: continue
        vf.append(textfile(job, lines, f"t{k}.txt") + f":fontsize={px}:fontcolor={col(x.get('color'))}:x={X}:y={Y}:text_align=C:line_spacing={px // 8}" + (f":box=1:boxcolor=black@0.6:boxborderw={px // 4}" if x.get("box") else f":borderw={max(2, px // 22)}:bordercolor=black@0.75") + f":alpha='clip(min((t-{p:.3f})/{fa:.3f},({q:.3f}-t)/{fa:.3f}),0,1)':enable='between(t,{p:.3f},{q:.3f})'")
    g += f"[{v}]" + ",".join(vf or ["null"]) + "[vo];"; mus = o.get("music")
    if mus:
        if not probe(mus)["audio"]: raise UserError(f"{Path(mus).name} has no sound in it.")
        args += ["-stream_loop", -1, "-i", mus]; g += f"[{n}:a:0]volume={float(o.get('mvol') if o.get('mvol') is not None else 60) / 100},aresample=48000,aformat=channel_layouts=stereo,atrim=0:{dur:.3f},afade=t=out:st={max(0, dur - 1.5):.3f}:d=1.5[m];[{a}][m]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.97:level=0[ao]"
    else: g += f"[{a}]anull[ao]"
    out = outpath("Video", str(o.get("name") or "").strip() or "Studio " + stamp(), ".mp4")
    ff(job, [*args, "-filter_complex", g, "-map", "[vo]", "-map", "[ao]", *X264, *AAC, "-t", f"{dur:.5f}", out], dur, .6, 1); return [out]


# ---------------------------------------------------------------- captions, made on this PC with whisper.cpp inside FFmpeg
WHISPER = {"fast": ("ggml-base-q5_1.bin", 59707625, "422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898"),
           "good": ("ggml-small-q5_1.bin", 190085487, "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb"),
           "best": ("ggml-large-v3-turbo-q5_0.bin", 574041195, "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2")}
MODELS = Path(os.environ.get("LOCALAPPDATA", str(HOME))) / "Tanto models"
if os.environ.get("TANTO_HOME"): MODELS = HOME / "models"
def have(): return {k: {"mb": round(v[1] / 1e6), "here": (MODELS / v[0]).is_file()} for k, v in WHISPER.items()}
_dl = threading.Lock()
def model(p, k):
    """The speech model, fetched the first time and checked against its published fingerprint."""
    name, n, sha = WHISPER.get(k) or WHISPER["fast"]; f = MODELS / name
    if f.is_file(): return name, 0
    with _dl:
        if f.is_file(): return name, 0
        MODELS.mkdir(parents=True, exist_ok=True); part = f.with_suffix(".part"); d, got = hashlib.sha256(), 0
        try:
            with net.get("https://huggingface.co/ggerganov/whisper.cpp/resolve/main/" + name, timeout=30) as r, open(part, "wb") as w:
                while b := r.read(1 << 18): w.write(b); d.update(b); got += len(b); p.job.step(.4 * got / n, f"Downloading the speech model, {got / 1e6:.0f} of {n / 1e6:.0f} MB. Only this once")
            if d.hexdigest() != sha: raise UserError("The speech model arrived damaged. Try again.")
            os.replace(part, f)
        except OSError: raise UserError("The download stopped. Check your connection and try again.")
        finally: part.unlink(missing_ok=True)
    return name, .4

def stime(t): t = max(0, round(t * 1000)); return f"{t // 3600000:02}:{t // 60000 % 60:02}:{t // 1000 % 60:02},{t % 1000:03}"
def read_srt(s):
    n = lambda x: sum(float(v) * m for v, m in zip(re.split("[:]", x.replace(",", ".")), (3600, 60, 1))); r = []
    for m in re.finditer(r"(\d+:\d+:\d+[.,]\d+) --> (\d+:\d+:\d+[.,]\d+)[^\n]*\n(.*?)(?=\n\s*\n|\Z)", s, re.S):
        t = " ".join(m[3].split())
        if t and not re.fullmatch(r"[\[(♪].*[\])♪]", t): r.append([n(m[1]), n(m[2]), t])
    return r

def listen(p, src, o, short):
    i = probe(src)
    if not i["audio"]: raise UserError(f"{Path(src).name} has no sound to turn into captions.")
    name, lo = model(p, o.get("model") or "fast"); tag = uuid.uuid4().hex[:10] + ".srt"; job = p.job; job.step(note="Listening"); lang = o.get("lang") or "auto"
    try: ff(job, ["-i", Path(src).resolve(), "-vn", "-map", "0:a:0", "-af", f"aresample=16000,aformat=channel_layouts=mono,whisper=model={name}:language={lang}:queue=25:destination={tag}:format=srt:max_len={16 if short else 0}" + (":translate=true" if o.get("english") else ""), "-f", "null", "-"], i["duration"], p.lo + (p.hi - p.lo) * lo, p.lo + (p.hi - p.lo) * .8, cwd=MODELS); s = (MODELS / tag).read_text("utf-8", "replace") if (MODELS / tag).exists() else ""
    finally: (MODELS / tag).unlink(missing_ok=True)
    r = read_srt(s)
    if not r: raise UserError(f"No speech found in {Path(src).name}.")
    return r, i

def ass(cues, w, h, style, color):
    c = str(color or "#ffffff").lstrip("#")[:6]; bgr = "&H00" + c[4:6] + c[2:4] + c[0:2]; T = lambda t: f"{int(t // 3600)}:{int(t // 60) % 60:02}:{t % 60:05.2f}"; tall = h > w
    st = {"clean": f"Segoe UI Semibold,{h * (.042 if tall else .068):.0f},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,{h * .003:.1f},0,2,{w * .06:.0f},{w * .06:.0f},{h * (.12 if tall else .06):.0f},1",
          "box": f"Segoe UI Semibold,{h * (.04 if tall else .062):.0f},&H00FFFFFF,&H00FFFFFF,&H50000000,&H50000000,0,0,0,0,100,100,0,0,3,{h * .012:.1f},0,2,{w * .06:.0f},{w * .06:.0f},{h * (.12 if tall else .07):.0f},1",
          "big": f"Arial Black,{h * (.056 if tall else .12):.0f},{bgr},{bgr},&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,{h * .006:.1f},0,{5 if tall else 2},{w * .05:.0f},{w * .05:.0f},{0 if tall else h * .1:.0f},1"}[style]
    esc = lambda t: t.replace("\\", "/").replace("{", "(").replace("}", ")"); fx = r"{\fscx82\fscy82\t(0,90,\fscx100\fscy100)}" if style == "big" else ""
    return f"[Script Info]\nScriptType: v4.00+\nPlayResX: {w}\nPlayResY: {h}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\nStyle: T,{st}\n\n[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n" + "".join(f"Dialogue: 0,{T(a)},{T(b)},T,,0,0,0,,{fx}{esc(t.upper() if style == 'big' else t)}\n" for a, b, t in cues)

@op("captions")
def captions(p, src, o):
    want = o.get("make") or "video"; style = o.get("style") if o.get("style") in ("clean", "box", "big") else "clean"; cues, i = listen(p, src, o, want == "video" and style == "big"); stem = Path(src).stem
    if want == "text": f = outpath("Documents", stem + " transcript", ".txt"); f.write_text("\n".join(c[2] for c in cues) + "\n", "utf-8"); p.job.data = {"text": "\n".join(c[2] for c in cues)}; return f
    if want == "srt" or not i["video"]: f = outpath("Documents", stem, ".srt"); f.write_text("".join(f"{k}\n{stime(a)} --> {stime(b)}\n{t}\n\n" for k, (a, b, t) in enumerate(cues, 1)), "utf-8"); p.job.data = {"text": "\n".join(c[2] for c in cues)}; return f
    p.job.step(note="Drawing the captions"); W, H = i["w"], i["h"]; (p.tmp / "c.ass").write_text(ass(cues, W, H, style, o.get("color")), "utf-8")
    return media.video(media.Part(p.job, p.lo + (p.hi - p.lo) * .8, p.hi), src, " captions", "subtitles=c.ass", i=i)


# ---------------------------------------------------------------- what one frame of a video will look like
class Quiet(Job):
    """A job nobody sees: no events, no history, results in a scratch folder."""
    def step(s, p=None, note=None):
        if s.cancelled.is_set(): raise Cancelled()
_pv, _snips, _plock = [None], {}, threading.Lock()
def grab(args):
    b = subprocess.run([FFMPEG, "-v", "error", *map(str, args), "-frames:v", "1", "-vf", "scale='min(1600,iw)':-2", "-q:v", "3", "-f", "mjpeg", "-"], capture_output=True, creationflags=NOWIN, timeout=30).stdout
    if not b: raise UserError("No preview for this moment.")
    return b
def vpreview(path, tool, opts, at=None):
    i = probe(path); need = media.need(i, "video", path); d = i["duration"] or 0; t = min(d / 3 if at is None else float(at), max(0, d - .2)); key = (path, os.path.getmtime(path), round(t, 2))
    with _plock:
        snip = _snips.get(key)
        if not snip or not os.path.exists(snip):
            (TMP / "view").mkdir(exist_ok=True); snip = str(TMP / "view" / (uuid.uuid4().hex[:10] + ".mp4"))
            r = subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", str(t), "-i", str(path), "-map", "0:v:0", "-an", "-frames:v", "3", "-vf", media.EVEN, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", "-pix_fmt", "yuv420p", snip], capture_output=True, creationflags=NOWIN, timeout=60)
            if r.returncode or not os.path.exists(snip): raise UserError("No preview for this moment.")
            if len(_snips) > 40: _snips.clear()
            _snips[key] = snip
    if not tool: return grab(["-i", snip])
    if tool not in media.OPS: raise UserError("No preview for this tool.")
    if _pv[0]: _pv[0].cancel()
    job = _pv[0] = Quiet("preview", "Preview"); core.making.dir = job.tmp
    try: out = media.OPS[tool](job, [snip], opts); return grab(["-i", out[0]])
    except Cancelled: raise UserError("Replaced by a newer preview.")
    finally: core.making.dir = None; shutil.rmtree(job.tmp, True)
