"""Video and audio tools. Every op takes (job, files, options) and returns output paths."""
import math, re, shutil, subprocess
from pathlib import Path
from core import *
from core import NOWIN

OPS = {}
X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
AAC = ["-c:a", "aac", "-b:a", "192k"]
EVEN = "scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1"
ACODEC = {"mp3": ["-c:a", "libmp3lame", "-q:a", "2"], "wav": ["-c:a", "pcm_s16le"], "flac": ["-c:a", "flac"],
          "m4a": ["-c:a", "aac", "-b:a", "224k"], "ogg": ["-c:a", "libvorbis", "-q:a", "6"], "opus": ["-c:a", "libopus", "-b:a", "160k", "-ar", "48000"]}


MOVIES = {".mp4", ".mkv", ".mov", ".m4v", ".avi", ".webm", ".wmv", ".flv", ".ts", ".mpg", ".mpeg", ".3gp"}


def with_picture(p, src, snd):
    """Puts treated sound back under the video it came from, without touching the picture."""
    out = outpath("Video", Path(snd).stem, ".mp4" if Path(src).suffix.lower() in (".mp4", ".mov", ".m4v") else ".mkv")
    p.ff(["-i", src, "-i", snd, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", *AAC, "-t", f"{probe(src)['duration']:.3f}", *(["-movflags", "+faststart"] if out.suffix == ".mp4" else []), out], probe(src)["duration"], .9, 1)
    Path(snd).unlink(missing_ok=True); return out


def op(name, each=True, pic=False):
    """Register an op. With each=True the op handles one file and batches come free. pic: a sound op that can keep a video's picture."""
    def deco(fn):
        def many(job, files, o):
            if not files:
                raise UserError("Add a file first.")
            out, n = [], len(files)
            for i, f in enumerate(files):
                job.step(note=Path(f).name if n > 1 else "")
                part = Part(job, i / n, (i + 1) / n); r = fn(part, f, o)
                if pic and o.get("keepvid", True) and Path(f).suffix.lower() in MOVIES and probe(f)["video"]: r = with_picture(part, f, r)
                out += r if isinstance(r, list) else [r]
            return out
        OPS[name] = many if each else fn
        return fn
    return deco


class Part:
    """A job seen through a slice of its progress bar."""
    def __init__(s, job, lo, hi): s.job, s.lo, s.hi = job, lo, hi
    def ff(s, args, dur=0, a=0.0, b=1.0):
        span = s.hi - s.lo
        ff(s.job, args, dur, s.lo + span * a, s.lo + span * b)
    @property
    def tmp(s): return s.job.tmp


def need(info, what, src):
    if not info[what]:
        raise UserError(f"{Path(src).name} has no {what} track.")


def video(p, src, suffix, vf=None, af=None, ext=".mp4", dur=None, pre=(), post=(), noaudio=False, i=None, enc=None):
    i = i or probe(src)
    need(i, "video", src)
    out = outpath("Video", Path(src).stem + suffix, ext)
    a = [*pre, "-i", src, "-map", "0:v:0", "-vf", (vf + "," if vf else "") + EVEN]
    if i["audio"] and not noaudio:
        a += ["-map", "0:a:0", *AAC, *(["-af", af] if af else [])]
    p.ff([*a, *(enc or X264), *post, out], dur or i["duration"])
    return out


def audio(p, src, suffix, af=None, dur=None, ext=None, pre=(), post=()):
    i = probe(src)
    need(i, "audio", src)
    ext = ext or Path(src).suffix.lower().lstrip(".")
    ext = ext if ext in ACODEC else "mp3"
    out = outpath("Audio", Path(src).stem + suffix, "." + ext)
    p.ff([*pre, "-i", src, "-vn", "-map", "0:a:0", *(["-af", af] if af else []), *ACODEC[ext], *post, out], dur or i["duration"])
    return out


def atempo(x):
    f = []
    while x > 2: f.append(2); x /= 2
    while x < .5: f.append(.5); x /= .5
    return ",".join(f"atempo={v:.5f}" for v in f + [x])


def span(i, o):
    a, b = secs(o.get("start")), secs(o.get("end"), i["duration"]) or i["duration"]
    b = min(b, i["duration"] or b)
    if b - a < .03:
        raise UserError("The end has to be after the start.")
    return a, b


FONT = "C:/Windows/Fonts/"
def textfile(p, text, name="t.txt", font="bahnschrift.ttf"):
    (p.tmp / name).write_text(text, "utf-8", newline="\n")
    src = Path(FONT + font)
    if not src.exists(): src = Path(FONT + "arialbd.ttf")
    shutil.copy(src, p.tmp / "f.ttf")
    return f"drawtext=fontfile=f.ttf:textfile={name}:expansion=none"


POS = {"tl": ("M", "M"), "tc": ("(W-w)/2", "M"), "tr": ("W-w-M", "M"), "c": ("(W-w)/2", "(H-h)/2"), "bl": ("M", "H-h-M"),
       "bc": ("(W-w)/2", "H-h-M"), "br": ("W-w-M", "H-h-M")}
def pos(k, text=False):
    x, y = POS.get(k, POS["br"])
    r = lambda s: s.replace("M", "24")
    x, y = r(x), r(y)
    if text:
        x, y = (s.replace("w", "tw").replace("W", "w").replace("h", "th").replace("H", "h") for s in (x, y))
    return x, y


def col(c): return "0x" + str(c or "#ffffff").lstrip("#")[:6]


# ================================================================ video
@op("shrink")
def shrink(p, src, o):
    mb = float(o.get("mb") or 10)
    i = probe(src); need(i, "video", src)
    out = outpath("Video", f"{Path(src).stem} {mb:g}MB", ".mp4")
    limit = mb * 1024 * 1024
    if i["size"] <= limit and Path(src).suffix.lower() == ".mp4":
        shutil.copy(src, out); return out
    d = max(i["duration"], .1)
    for tries, factor in enumerate((.95, .85, .7)):
        total = limit * 8 * factor / d
        ab = 0 if not i["audio"] else 128e3 if total > 1.2e6 else 64e3 if total > 3e5 else 32e3
        vb = total - ab - 4000
        if vb < 25e3:
            raise UserError(f"{d/60:.0f} minutes won't fit in {mb:g} MB. Trim it or raise the limit.")
        fps = min(i["fps"], 60 if vb > 3.5e6 else 30)
        h = i["h"]
        for cand in (2160, 1440, 1080, 720, 540, 480, 360, 240, 144):
            if cand <= i["h"]:
                h = cand
                if vb / (cand * cand * i["w"] / i["h"] * fps) > .045: break
        base = ["-i", src, "-map", "0:v:0", "-vf", f"fps={fps},scale=-2:{h//2*2},setsar=1", "-c:v", "libx264", "-preset", "fast" if d < 600 else "veryfast",
                "-b:v", int(vb), "-pix_fmt", "yuv420p", "-passlogfile", "pass"]
        p.ff([*base, "-pass", 1, "-an", "-f", "null", "NUL"], d, 0, .4)
        p.ff([*base, "-maxrate", int(vb * 1.5), "-bufsize", int(vb * 2), "-pass", 2,
              *(["-map", "0:a:0", "-c:a", "aac", "-b:a", int(ab)] if ab else []), "-movflags", "+faststart", out], d, .4, 1)
        if out.stat().st_size <= limit: return out
    raise UserError(f"Couldn't get this under {mb:g} MB. Trim it first.")


@op("trim")
def trim(p, src, o):
    i = probe(src); a, b = span(i, o)
    if o.get("fast"):
        out = outpath("Video", Path(src).stem + " trim", Path(src).suffix)
        p.ff(["-ss", a, "-to", b, "-i", src, "-map", "0", "-dn", "-ignore_unknown", "-c", "copy", "-avoid_negative_ts", "make_zero", out], b - a)
        return out
    return video(p, src, " trim", pre=["-ss", a, "-to", b], dur=b - a, i=i)


@op("vjoin", each=False)
def vjoin(job, files, o):
    if len(files) < 2: raise UserError("Add at least two videos.")
    inf = [probe(f) for f in files]
    for f, i in zip(files, inf): need(i, "video", f)
    w, h = inf[0]["w"] // 2 * 2, inf[0]["h"] // 2 * 2
    fps = min(60, max(i["fps"] for i in inf))
    args, g, n = [], "", 0
    for k, (f, i) in enumerate(zip(files, inf)):
        args += ["-i", f]
        g += f"[{k}:v:0]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:-1:-1,setsar=1,fps={fps},format=yuv420p[v{k}];"
        g += (f"[{k}:a:0]aresample=48000,aformat=channel_layouts=stereo,apad,atrim=0:{i['duration']}" if i["audio"]
              else f"anullsrc=r=48000:cl=stereo,atrim=0:{i['duration']}") + f",asetpts=PTS-STARTPTS[a{k}];"
    g += "".join(f"[v{k}][a{k}]" for k in range(len(files))) + f"concat=n={len(files)}:v=1:a=1[v][a]"
    out = outpath("Video", Path(files[0]).stem + " joined", ".mp4")
    ff(job, [*args, "-filter_complex", g, "-map", "[v]", "-map", "[a]", *X264, *AAC, out], sum(i["duration"] for i in inf))
    return [out]


@op("gif")
def gif(p, src, o):
    i = probe(src); a, b = span(i, o)
    out = outpath("Video", Path(src).stem, ".gif")
    w, fps = int(o.get("width") or 480), int(o.get("fps") or 15)
    dith = {"smooth": "sierra2_4a", "pattern": "bayer:bayer_scale=3", "none": "none"}[o.get("dither") or "smooth"]
    p.ff(["-ss", a, "-to", b, "-i", src, "-filter_complex",
          f"[0:v]fps={fps},scale='min({w},iw)':-2:flags=lanczos,split[x][y];[x]palettegen=max_colors={int(o.get('colors') or 256)}:stats_mode=diff[p];[y][p]paletteuse=dither={dith}:diff_mode=rectangle",
          "-loop", 0, out], b - a)
    return out


@op("vconvert")
def vconvert(p, src, o):
    f = o.get("format") or "mp4"
    i = probe(src)
    if f == "webm":
        return video(p, src, "", ext=".webm", i=i, enc=["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-row-mt", "1", "-deadline", "good", "-cpu-used", "5", "-pix_fmt", "yuv420p", "-c:a", "libopus", "-b:a", "128k"])
    if f == "av1":
        return video(p, src, " AV1", ext=".mp4", i=i, enc=["-c:v", "libsvtav1", "-crf", "32", "-preset", "9", "-pix_fmt", "yuv420p", "-movflags", "+faststart"])
    if f == "h265":
        return video(p, src, " H265", ext=".mp4", i=i, enc=["-c:v", "libx265", "-x265-params", "log-level=error", "-crf", "24", "-preset", "fast", "-pix_fmt", "yuv420p", "-tag:v", "hvc1", "-movflags", "+faststart"])
    return video(p, src, "", ext="." + f, i=i)


@op("compress")
def compress(p, src, o):
    q = int(o.get("quality") or 28)
    return video(p, src, " small", enc=["-c:v", "libx264", "-preset", "medium", "-crf", str(q), "-pix_fmt", "yuv420p", "-movflags", "+faststart"])


@op("vresize")
def vresize(p, src, o): return video(p, src, f" {o.get('height') or 720}p", f"scale=-2:{int(o.get('height') or 720)}:flags=lanczos")


def croprect(i, o):
    r = o.get("rect") or {"x": 0, "y": 0, "w": 1, "h": 1}
    w, h = max(2, int(i["w"] * r["w"]) // 2 * 2), max(2, int(i["h"] * r["h"]) // 2 * 2)
    return w, h, min(int(i["w"] * r["x"]), i["w"] - w), min(int(i["h"] * r["y"]), i["h"] - h)


@op("vcrop")
def vcrop(p, src, o):
    i = probe(src); need(i, "video", src)
    return video(p, src, " crop", "crop=%d:%d:%d:%d" % croprect(i, o), i=i)


@op("censor")
def censor(p, src, o):
    i = probe(src); need(i, "video", src)
    w, h, x, y = croprect(i, o)
    fx = {"blur": f"boxblur={max(2, min(w, h)//12)}:2", "pixel": f"scale={max(1,w//24)}:-1:flags=neighbor,scale={w}:{h}:flags=neighbor", "black": "drawbox=t=fill:c=black"}[o.get("style") or "blur"]
    return video(p, src, " censored", f"split[m][c];[c]crop={w}:{h}:{x}:{y},{fx}[b];[m][b]overlay={x}:{y}", i=i)


@op("reframe")
def reframe(p, src, o):
    w, h = {"9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350), "16:9": (1920, 1080)}[o.get("ratio") or "9:16"]
    if o.get("fill") == "crop": g = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    elif o.get("fill") == "black": g = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:-1:-1"
    else: g = (f"split[a][b];[a]scale={w//4}:{h//4}:force_original_aspect_ratio=increase,crop={w//4}:{h//4},boxblur=12:2,eq=brightness=-0.12,scale={w}:{h}[bg];"
               f"[b]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2")
    return video(p, src, " " + (o.get("ratio") or "9:16").replace(":", "x"), g)


@op("vrotate")
def vrotate(p, src, o):
    f = {"90": "transpose=1", "180": "hflip,vflip", "270": "transpose=2", "h": "hflip", "v": "vflip"}[str(o.get("turn") or "90")]
    return video(p, src, " turned", f)


@op("vspeed")
def vspeed(p, src, o):
    x = float(o.get("speed") or 2); i = probe(src)
    af = atempo(x) if o.get("pitch", True) else f"aresample=48000,asetrate={48000*x:.0f},aresample=48000"
    return video(p, src, f" {x:g}x", f"setpts=PTS/{x}" + (f",fps={min(60, i.get('fps', 30))}"), af, dur=i["duration"] / x, i=i)


@op("vfps")
def vfps(p, src, o): return video(p, src, f" {o.get('fps') or 30}fps", f"fps={int(o.get('fps') or 30)}")


@op("slowmo")
def slowmo(p, src, o):
    x = float(o.get("factor") or 2); i = probe(src)
    return video(p, src, " slowmo", f"scale='min(1280,iw)':-2,setpts=PTS*{x},minterpolate=fps={int(min(60, i.get('fps', 30)))}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1",
                 atempo(1 / x), dur=i["duration"] * x, i=i)


@op("vmute")
def vmute(p, src, o):
    i = probe(src); need(i, "video", src)
    out = outpath("Video", Path(src).stem + " muted", Path(src).suffix)
    p.ff(["-i", src, "-map", "0:v:0", "-c", "copy", "-an", out], i["duration"]); return out


@op("vaudio")
def vaudio(p, src, o):
    i = probe(src); need(i, "video", src)
    a = o.get("track")
    if not a: raise UserError("Pick the audio to add.")
    need(probe(a), "audio", a)
    mix = o.get("mode") == "mix" and i["audio"]
    vol = float(o.get("volume") or 100) / 100
    g = f"[1:a]volume={vol},apad[n];" + ("[0:a][n]amix=inputs=2:duration=first:normalize=0,alimiter[a]" if mix else "[n]anull[a]")
    out = outpath("Video", Path(src).stem + " audio", ".mp4")
    p.ff(["-i", src, "-stream_loop", -1, "-i", a, "-filter_complex", g, "-map", "0:v:0", "-map", "[a]", "-vf", EVEN, *X264, *AAC, "-t", i["duration"], out], i["duration"])
    return out


@op("vloop")
def vloop(p, src, o):
    n = max(2, int(o.get("times") or 3)); i = probe(src)
    return video(p, src, f" x{n}", pre=["-stream_loop", n - 1], dur=i["duration"] * n, i=i)


def shortclip(i, what):
    if i.get("w", 0) * i.get("h", 0) * i["duration"] * i.get("fps", 30) * 1.5 > 6e9:
        raise UserError(f"{what} holds every frame in memory, and this video is too long for that. Trim it first.")


@op("vreverse")
def vreverse(p, src, o):
    i = probe(src); shortclip(i, "Reversing")
    return video(p, src, " reversed", "reverse", "areverse", i=i)


@op("boomerang")
def boomerang(p, src, o):
    i = probe(src); shortclip(i, "Boomerang")
    return video(p, src, " boomerang", "split[a][b];[b]reverse[r];[a][r]concat=n=2:v=1", noaudio=True, dur=i["duration"] * 2, i=i)


@op("frame")
def frame(p, src, o):
    i = probe(src); need(i, "video", src)
    t = max(0, min(secs(o.get("time")), i["duration"] - .05))
    out = outpath("Images", f"{Path(src).stem} {t:.2f}s", "." + (o.get("format") or "png"))
    p.ff(["-ss", t, "-i", src, "-frames:v", 1, "-q:v", 2, out]); return out


@op("sheet")
def sheet(p, src, o):
    i = probe(src); need(i, "video", src)
    c, r = int(o.get("cols") or 4), int(o.get("rows") or 4)
    out = outpath("Images", Path(src).stem + " sheet", ".jpg")
    p.ff(["-i", src, "-vf", f"fps={c*r/max(.1, i['duration']):.6f}:round=up,scale=480:-2,tile={c}x{r}:padding=8:margin=8:color=0x02060f", "-frames:v", 1, "-q:v", 2, out], i["duration"])
    return out


@op("frames")
def frames(p, src, o):
    i = probe(src); need(i, "video", src)
    every = max(.02, float(o.get("every") or 1))
    if i["duration"] / every > 5000: raise UserError("That would make over 5,000 images. Use a longer gap.")
    d = outpath("Images", Path(src).stem + " frames", ""); d.mkdir()
    p.ff(["-i", src, "-vf", f"fps=1/{every}", "-q:v", 2, d / "%05d.jpg"], i["duration"]); return d


@op("subs")
def subs(p, src, o):
    s = o.get("subs")
    if not s: raise UserError("Pick a subtitle file (.srt, .ass or .vtt).")
    n = "s" + Path(s).suffix.lower(); shutil.copy(s, p.tmp / n)
    st = "" if n.endswith("ass") else f":force_style='FontName=Bahnschrift,FontSize={int(o.get('size') or 22)},Outline=1.5,Shadow=0,MarginV=28'"
    return video(p, src, " subtitled", f"subtitles={n}{st}")


@op("vtext")
def vtext(p, src, o):
    if not (o.get("text") or "").strip(): raise UserError("Type the text to add.")
    x, y = pos(o.get("pos"), True)
    i = probe(src); need(i, "video", src)
    box = ":box=1:boxcolor=black@0.55:boxborderw=14" if o.get("box") else ":borderw=2:bordercolor=black@0.7"
    return video(p, src, " text", textfile(p, o["text"]) + f":fontsize={i['h']*float(o.get('size') or 6)/100:.0f}:fontcolor={col(o.get('color'))}@{float(o.get('opacity') or 100)/100}:x={x}:y={y}{box}", i=i)


@op("vlogo")
def vlogo(p, src, o):
    lg = o.get("logo")
    if not lg: raise UserError("Pick a picture to overlay.")
    i = probe(src); need(i, "video", src); x, y = pos(o.get("pos"))
    out = outpath("Video", Path(src).stem + " logo", ".mp4")
    g = f"[1:v]scale={int(i['w']*float(o.get('size') or 15)/100)}:-1,format=rgba,colorchannelmixer=aa={float(o.get('opacity') or 100)/100}[l];[0:v][l]overlay={x}:{y},{EVEN}[v]"
    p.ff(["-i", src, "-i", lg, "-filter_complex", g, "-map", "[v]", "-map", "0:a?", *X264, *AAC, out], i["duration"]); return out


@op("pip")
def pip(p, src, o):
    s = o.get("second")
    if not s: raise UserError("Pick the second video.")
    i = probe(src); need(i, "video", src); need(probe(s), "video", s); x, y = pos(o.get("pos"))
    out = outpath("Video", Path(src).stem + " pip", ".mp4")
    g = f"[1:v]scale={int(i['w']*float(o.get('size') or 30)/100)//2*2}:-2,pad=iw+8:ih+8:4:4:white[l];[0:v][l]overlay={x}:{y}:eof_action=pass,{EVEN}[v]"
    p.ff(["-i", src, "-i", s, "-filter_complex", g, "-map", "[v]", "-map", "0:a?", *X264, *AAC, out], i["duration"]); return out


@op("vfade")
def vfade(p, src, o):
    i = probe(src); a, b, d = float(o.get("fin") or 0), float(o.get("fout") or 0), i["duration"]
    v, u = [], []
    if a: v.append(f"fade=t=in:d={a}"); u.append(f"afade=t=in:d={a}")
    if b: v.append(f"fade=t=out:st={max(0,d-b)}:d={b}"); u.append(f"afade=t=out:st={max(0,d-b)}:d={b}")
    if not v: raise UserError("Set a fade in or a fade out.")
    return video(p, src, " fade", ",".join(v), ",".join(u), i=i)


@op("vcolor")
def vcolor(p, src, o):
    g = lambda k, d=0: float(o.get(k) if o.get(k) not in (None, "") else d)
    f = f"eq=brightness={g('brightness')/200:.3f}:contrast={1+g('contrast')/100:.3f}:saturation={max(0,1+g('saturation')/100):.3f}:gamma={2**(g('shadows')/100):.3f}"
    if g("temp"): f += f",colortemperature=temperature={6500-g('temp')*35:.0f}"
    return video(p, src, " graded", f)


LOOKS = {"bw": "hue=s=0,eq=contrast=1.15", "blueprint": "hue=s=0,eq=contrast=1.2,colorchannelmixer=.15:0:0:0:0:.35:0:0:0:0:1:0,curves=b='0/0.12 1/1'",
         "vhs": "rgbashift=rh=-4:bh=4,noise=alls=18:allf=t,eq=saturation=1.4:contrast=.95,gblur=sigma=.8", "film": "curves=preset=vintage,noise=alls=9:allf=t,vignette",
         "neon": "eq=saturation=2.2:contrast=1.25,gblur=sigma=.4", "dream": "split[a][b];[b]gblur=sigma=18,eq=brightness=.06[c];[a][c]blend=all_mode=screen:all_opacity=.45",
         "ink": "edgedetect=low=.08:high=.2,negate", "glitch": "rgbashift=rh=12:bh=-12:gv=5,noise=alls=25:allf=t"}
@op("vlook")
def vlook(p, src, o): return video(p, src, " " + (o.get("look") or "bw"), LOOKS[o.get("look") or "bw"])


@op("stabilize")
def stabilize(p, src, o):
    i = probe(src); s = int(o.get("strength") or 15)
    p.ff(["-i", src, "-vf", "vidstabdetect=shakiness=8:result=t.trf", "-f", "null", "NUL"], i["duration"], 0, .5)
    out = outpath("Video", Path(src).stem + " stable", ".mp4")
    p.ff(["-i", src, "-map", "0:v:0", "-map", "0:a?", "-vf", f"vidstabtransform=input=t.trf:smoothing={s}:optzoom=1,unsharp=5:5:0.6," + EVEN, *X264, *AAC, out], i["duration"], .5, 1)
    return out


@op("vdenoise")
def vdenoise(p, src, o):
    s = {"light": "2:1.5:3:3", "medium": "4:3:6:4.5", "strong": "8:6:12:9"}[o.get("strength") or "medium"]
    return video(p, src, " clean", f"hqdn3d={s}")


@op("sidebyside", each=False)
def sidebyside(job, files, o):
    if len(files) != 2: raise UserError("Add exactly two videos.")
    A, B = map(probe, files)
    for f, i in zip(files, (A, B)): need(i, "video", f)
    st = o.get("layout") == "stack"
    dim = "scale=1280:-2" if st else "scale=-2:720"
    out = outpath("Video", Path(files[0]).stem + " vs " + Path(files[1]).stem, ".mp4")
    fps = min(60, max(A["fps"], B["fps"]))
    ff(job, ["-i", files[0], "-i", files[1], "-filter_complex", f"[0:v]{dim},setsar=1,fps={fps}[a];[1:v]{dim},setsar=1,fps={fps}[b];[a][b]{'vstack' if st else 'hstack'}=inputs=2:shortest=1,{EVEN}[v]",
             "-map", "[v]", "-map", "0:a?", *X264, *AAC, "-shortest", out], min(A["duration"], B["duration"]))
    return [out]


@op("slideshow", each=False)
def slideshow(job, files, o):
    if not files: raise UserError("Add some pictures.")
    d, fade = max(.5, float(o.get("secs") or 3)), .5
    w, h = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080)}[o.get("ratio") or "16:9"]
    a, g, n = [], "", len(files)
    for k, f in enumerate(files):
        a += ["-loop", 1, "-t", d + fade, "-framerate", 30, "-i", f]
        g += f"[{k}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:-1:-1:black,setsar=1,fps=30,format=yuv420p[s{k}];"
    last = "s0"
    for k in range(1, n):
        g += f"[{last}][s{k}]xfade=transition={o.get('move') or 'fade'}:duration={fade}:offset={k*d:.3f}[x{k}];"; last = f"x{k}"
    g += f"[{last}]null[v]"
    tot = n * d + fade; mus = o.get("music")
    if mus: a += ["-stream_loop", -1, "-i", mus]
    out = outpath("Video", "slideshow " + stamp(), ".mp4")
    ff(job, [*a, "-filter_complex", g, "-map", "[v]", *(["-map", f"{n}:a:0", *AAC, "-af", f"afade=t=out:st={max(0,tot-1.5)}:d=1.5"] if mus else []), *X264, "-t", tot, out], tot)
    return [out]


@op("vsplit")
def vsplit(p, src, o):
    i = probe(src); need(i, "video", src); s = max(1, float(o.get("secs") or 60))
    d = outpath("Video", Path(src).stem + " parts", ""); d.mkdir()
    p.ff(["-i", src, "-map", "0:v:0", "-map", "0:a?", "-vf", EVEN, *X264[:-2], *AAC, "-force_key_frames", f"expr:gte(t,n_forced*{s})", "-f", "segment", "-segment_time", s, "-reset_timestamps", 1, d / "part %03d.mp4"], i["duration"])
    return d


@op("vstrip")
def vstrip(p, src, o):
    i = probe(src); out = outpath("Video" if i["video"] else "Audio", Path(src).stem + " clean", Path(src).suffix)
    p.ff(["-i", src, "-map", "0:v:0?", "-map", "0:a?", "-c", "copy", "-map_metadata", -1, "-map_chapters", -1, "-fflags", "+bitexact", out], i["duration"]); return out


@op("thumbcover")
def thumbcover(p, src, o):
    pic = o.get("pic")
    if not pic: raise UserError("Pick the cover picture.")
    out = outpath("Video", Path(src).stem + " cover", ".mp4"); i = probe(src); need(i, "video", src)
    p.ff(["-i", pic, "-vf", "scale='min(1280,iw)':-2", "-frames:v", 1, "-q:v", 3, "c.jpg"])
    p.ff(["-i", src, "-i", "c.jpg", "-map", "0:v:0", "-map", "0:a?", "-map", 1, "-filter:v:0", EVEN, "-c:v:0", "libx264", "-preset:v:0", "veryfast", "-crf:v:0", "20", "-pix_fmt:v:0", "yuv420p",
          *AAC, "-c:v:1", "copy", "-disposition:v:1", "attached_pic", out], i["duration"]); return out


# ================================================================ audio
@op("extract")
def extract(p, src, o): return audio(p, src, "", ext=o.get("format") or "mp3")

@op("aconvert")
def aconvert(p, src, o): return audio(p, src, "", ext=o.get("format") or "mp3")

@op("atrim")
def a_trim(p, src, o):
    a, b = span(probe(src), o)
    return audio(p, src, " trim", pre=["-ss", a, "-to", b], dur=b - a)

@op("ajoin", each=False)
def ajoin(job, files, o):
    if len(files) < 2: raise UserError("Add at least two audio files.")
    inf = [probe(f) for f in files]
    for f, i in zip(files, inf): need(i, "audio", f)
    x = float(o.get("cross") or 0); x = min([x] + [i["duration"] / 2.1 for i in inf])
    a = [z for f in files for z in ("-i", f)]
    g = "".join(f"[{k}:a:0]aresample=48000,aformat=channel_layouts=stereo[a{k}];" for k in range(len(files)))
    if x > .05:
        last = "a0"
        for k in range(1, len(files)): g += f"[{last}][a{k}]acrossfade=d={x}[c{k}];"; last = f"c{k}"
        g += f"[{last}]anull[o]"
    else: g += "".join(f"[a{k}]" for k in range(len(files))) + f"concat=n={len(files)}:v=0:a=1[o]"
    out = outpath("Audio", Path(files[0]).stem + " joined", ".mp3")
    ff(job, [*a, "-filter_complex", g, "-map", "[o]", *ACODEC["mp3"], out], sum(i["duration"] for i in inf)); return [out]

@op("avolume", pic=True)
def avolume(p, src, o): return audio(p, src, " volume", f"volume={float(o.get('db') or 0)}dB" + (",alimiter=limit=0.97" if o.get("limit", True) else ""))

@op("loudness", pic=True)
def loudness(p, src, o): return audio(p, src, " levelled", f"loudnorm=I={float(o.get('lufs') or -14)}:TP=-1:LRA=11,aresample=48000")

@op("anoise", pic=True)
def anoise(p, src, o): return audio(p, src, " clean", f"highpass=f=70,afftdn=nr={float(o.get('amount') or 18)}:nf=-35:tn=1")

@op("eq", pic=True)
def eq(p, src, o):
    g = lambda k: float(o.get(k) or 0)
    return audio(p, src, " eq", f"bass=g={g('bass')}:f=100,equalizer=f=1000:t=q:w=1:g={g('mid')},treble=g={g('treble')}:f=6000,alimiter=limit=0.97")

@op("aspeed")
def aspeed(p, src, o):
    x = float(o.get("speed") or 1.25); return audio(p, src, f" {x:g}x", atempo(x), dur=probe(src)["duration"] / x)

@op("pitch", pic=True)
def pitch(p, src, o):
    n = float(o.get("semi") or 0); return audio(p, src, f" pitch {n:+g}", f"rubberband=pitch={2**(n/12):.6f}")

@op("nightcore")
def nightcore(p, src, o):
    x = float(o.get("speed") or 1.25); return audio(p, src, " nightcore", f"aresample=48000,asetrate={48000*x:.0f},aresample=48000,bass=g=3", dur=probe(src)["duration"] / x)

@op("slowed")
def slowed(p, src, o):
    x = float(o.get("speed") or .85); w = float(o.get("reverb") or 40) / 100
    return audio(p, src, " slowed + reverb", f"aresample=48000,asetrate={48000*x:.0f},aresample=48000,aecho=0.9:0.85:60|97|151|233:{.42*w+.05:.2f}|{.35*w+.03:.2f}|{.28*w+.02:.2f}|{.2*w+.01:.2f},alimiter=limit=0.97", dur=probe(src)["duration"] / x)

@op("afade", pic=True)
def afade(p, src, o):
    d = probe(src)["duration"]; a, b = float(o.get("fin") or 0), float(o.get("fout") or 0); f = []
    if a: f.append(f"afade=t=in:d={a}")
    if b: f.append(f"afade=t=out:st={max(0,d-b)}:d={b}")
    if not f: raise UserError("Set a fade in or a fade out.")
    return audio(p, src, " fade", ",".join(f))

@op("desilence")
def desilence(p, src, o):
    t, k = float(o.get("level") or -40), float(o.get("keep") or .25)
    return audio(p, src, " tight", f"silenceremove=start_periods=1:start_threshold={t}dB:stop_periods=-1:stop_duration={k+.1}:stop_silence={k}:stop_threshold={t}dB")

@op("channels", pic=True)
def channels(p, src, o):
    m = {"mono": "pan=mono|c0=.5*c0+.5*c1", "left": "pan=stereo|c0=c0|c1=c0", "right": "pan=stereo|c0=c1|c1=c1", "swap": "pan=stereo|c0=c1|c1=c0"}[o.get("mode") or "mono"]
    return audio(p, src, " " + (o.get("mode") or "mono"), "aformat=channel_layouts=stereo," + m)

@op("areverse")
def a_reverse(p, src, o):
    if probe(src)["duration"] > 1800: raise UserError("Reversing works on audio up to 30 minutes.")
    return audio(p, src, " reversed", "areverse")

@op("eightd", pic=True)
def eightd(p, src, o): return audio(p, src, " 8D", f"aformat=channel_layouts=stereo,apulsator=hz={float(o.get('hz') or .1)}:amount=0.95,aecho=0.9:0.9:40:0.15")

@op("karaoke", pic=True)
def karaoke(p, src, o):
    if (probe(src).get("ch") or 0) < 2: raise UserError("This needs a stereo song: it cancels whatever is in the centre.")
    return audio(p, src, " karaoke", "asplit[a][b];[a]lowpass=f=140[l];[b]pan=stereo|c0=c0-c1|c1=c1-c0,highpass=f=140[h];[l][h]amix=inputs=2:normalize=0,alimiter=limit=0.97")

VOICES = {"chipmunk": "rubberband=pitch=1.6", "deep": "rubberband=pitch=0.68", "robot": "afftfilt=real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':win_size=512:overlap=0.75",
          "radio": "highpass=f=400,lowpass=f=3000,acrusher=bits=8:mix=0.35,volume=1.6", "phone": "highpass=f=300,lowpass=f=3400,volume=1.8", "cave": "aecho=0.8:0.88:180|360|540:0.5|0.3|0.2",
          "alien": "rubberband=pitch=1.25,vibrato=f=9:d=0.7", "monster": "rubberband=pitch=0.55,bass=g=8,aecho=0.8:0.8:30:0.4", "underwater": "lowpass=f=600,vibrato=f=3:d=0.4,volume=1.8", "whisper": "afftfilt=real='hypot(re,im)*cos((random(0)*2-1)*2*3.14)':imag='hypot(re,im)*sin((random(1)*2-1)*2*3.14)':win_size=128:overlap=0.8"}
@op("voicefx", pic=True)
def voicefx(p, src, o): return audio(p, src, " " + (o.get("voice") or "deep"), "aresample=48000," + VOICES[o.get("voice") or "deep"] + ",alimiter=limit=0.97")

@op("waveform")
def waveform(p, src, o):
    need(probe(src), "audio", src); out = outpath("Images", Path(src).stem + " waveform", ".png")
    bg = "" if o.get("clear") else f"color=c={col(o.get('bg') or '#02060f')}:s=1920x480[b];"
    g = bg + f"[0:a]aformat=channel_layouts=mono,showwavespic=s=1920x480:colors={col(o.get('color') or '#2f6bff')}:scale=sqrt[w]" + ("" if o.get("clear") else ";[b][w]overlay=format=auto")
    p.ff(["-i", src, "-filter_complex", g + ("" if not o.get("clear") else ";[w]null"), "-frames:v", 1, out]); return out

@op("spectrogram")
def spectrogram(p, src, o):
    need(probe(src), "audio", src); out = outpath("Images", Path(src).stem + " spectrum", ".png")
    p.ff(["-i", src, "-lavfi", "showspectrumpic=s=1600x720:color=cool:legend=1", "-frames:v", 1, out]); return out

@op("visualizer")
def visualizer(p, src, o):
    i = probe(src); need(i, "audio", src); c = col(o.get("color") or "#2f6bff")
    v = {"bars": f"showfreqs=s=1280x420:mode=bar:ascale=sqrt:fscale=log:win_size=1024:colors={c}|{c},fps=30",
         "wave": f"aformat=channel_layouts=mono,showwaves=s=1280x420:mode=cline:rate=30:colors={c}", "scope": "aformat=channel_layouts=stereo,avectorscope=s=720x720:rate=30:draw=line:scale=sqrt:rc=40:gc=110:bc=255"}[o.get("style") or "bars"]
    t = (o.get("title") or "").strip(); pic = o.get("pic")
    bg = (f"[1:v]scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,eq=brightness=-0.25,setsar=1,fps=30[b];" if pic else "color=c=0x02060f:s=1280x720:r=30[b];")
    g = bg + f"[0:a]{v},format=rgba,colorkey=black:0.12:0.1[w];[b][w]overlay=(W-w)/2:(H-h)/2:shortest=1"
    if t: g += "," + textfile(p, t) + ":fontsize=46:fontcolor=white:x=(w-tw)/2:y=h-96"
    out = outpath("Video", Path(src).stem + " visualizer", ".mp4")
    p.ff(["-i", src, *(["-loop", 1, "-i", pic] if pic else []), "-filter_complex", g + ",format=yuv420p[v]", "-map", "[v]", "-map", "0:a:0", *X264, *AAC, "-t", i["duration"], out], i["duration"]); return out

@op("tags")
def tags(p, src, o):
    i = probe(src); ext = Path(src).suffix.lower(); out = outpath("Audio", Path(src).stem, ext); a = ["-i", src]
    pic = o.get("cover")
    if pic:
        if ext not in (".mp3", ".m4a", ".flac"): raise UserError("Cover art works with MP3, M4A and FLAC.")
        p.ff(["-i", pic, "-vf", "scale='min(1000,iw)':-2", "-frames:v", 1, "-q:v", 3, "c.jpg"]); a += ["-i", "c.jpg", "-map", "0:a", "-map", "1:v", "-c:v", "copy", "-disposition:v", "attached_pic"]
    else: a += ["-map", "0"]
    for k in ("title", "artist", "album", "date", "genre", "track"):
        if o.get(k) not in (None, ""): a += ["-metadata", f"{k}={o[k]}"]
    p.ff([*a, "-c:a", "copy", *([] if pic else ["-c:v", "copy"]), *(["-id3v2_version", 3] if ext == ".mp3" else []), out], i["duration"]); return out

@op("ringtone")
def ringtone(p, src, o):
    i = probe(src); s = secs(o.get("start")); d = min(float(o.get("length") or 30), max(.5, i["duration"] - s)); need(i, "audio", src)
    ext = o.get("format") or "m4r"; out = outpath("Audio", Path(src).stem + " ringtone", "." + ext)
    p.ff(["-ss", s, "-t", d, "-i", src, "-vn", "-map", "0:a:0", "-af", f"loudnorm=I=-12:TP=-1,afade=t=in:d=0.05,afade=t=out:st={max(0,d-1)}:d=1", *(ACODEC["m4a"] + ["-f", "ipod"] if ext == "m4r" else ACODEC["mp3"]), "-ar", 44100, out], d); return out


def mediainfo(path):
    i = probe(path); st = i.pop("streams")
    i["tracks"] = [{k: s.get(k) for k in ("index", "codec_type", "codec_long_name", "profile", "width", "height", "pix_fmt", "avg_frame_rate", "sample_rate", "channels", "bit_rate") if s.get(k) not in (None, "0/0")} for s in st]
    return i


# ---------------------------------------------------------------- what the viewer needs: a film strip, a waveform, a playable copy
_seen = {}
def _once(kind, path, make):
    p = Path(path)
    if not p.is_file(): raise UserError(f"File not found: {p.name}")
    k = (kind, str(p), p.stat().st_mtime_ns, p.stat().st_size)
    if k not in _seen:
        if len(_seen) > 60: _seen.clear()
        _seen[k] = make(p)
    return _seen[k]

def strip(path, n=24, high=88):
    """One JPEG with n evenly spaced frames next to each other."""
    n = max(4, min(60, int(n))); high = max(40, min(480, int(high) // 2 * 2))
    def make(p):
        i = probe(p); d = i["duration"] or 1
        if not i["video"]: raise UserError("There's no picture in this file.")
        r = subprocess.run([FFMPEG, "-v", "error", *(["-skip_frame", "nokey"] if d > 20 else []), "-i", str(p), "-an", "-sn", "-vf", f"fps={n / d:.6f}:round=up,scale=-2:'min({high},ih)',tile={n}x1:padding=0", "-frames:v", "1", "-q:v", "5", "-f", "mjpeg", "-"], capture_output=True, creationflags=NOWIN | 0x4000, timeout=90)
        if not r.stdout: raise UserError("No preview for this file.")
        return r.stdout
    return _once(f"strip{n}x{high}", path, make)

def peaks(path, n=600):
    """How loud each of n slices is, 0 to 1."""
    n = max(50, min(2000, int(n)))
    def make(p):
        import numpy as np
        d = probe(p)["duration"] or 1; sr = 8000 if d < 1800 else 2000
        r = subprocess.run([FFMPEG, "-v", "error", "-i", str(p), "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"], capture_output=True, creationflags=NOWIN | 0x4000, timeout=120)
        a = np.abs(np.frombuffer(r.stdout[:len(r.stdout) // 2 * 2], np.int16).astype(np.int32))
        if not len(a): raise UserError("There's no sound in this file.")
        e = np.linspace(0, len(a), n + 1).astype(int); v = np.array([a[x:max(y, x + 1)].max() if x < len(a) else 0 for x, y in zip(e, e[1:])]); return [round(float(x), 3) for x in v / max(1, v.max())]
    return _once(f"peaks{n}", path, make)

def playable(path):
    """A small copy for files the window can't play by itself (AVI, WMV, ProRes...)."""
    def make(p):
        i = probe(p)
        if (i["duration"] or 0) > 1200: raise UserError("This video is too long to preview, but the tool still works.")
        d = TMP / "view"; d.mkdir(exist_ok=True); out = d / (uuid.uuid4().hex[:10] + (".mp4" if i["video"] else ".m4a"))
        r = subprocess.run([FFMPEG, "-v", "error", "-y", "-i", str(p), *(["-vf", "scale=-2:'min(540,ih)',format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27"] if i["video"] else ["-vn"]), "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-sn", str(out)], capture_output=True, creationflags=NOWIN | 0x4000, timeout=300)
        if r.returncode or not out.exists(): raise UserError("No preview for this file, but the tool still works.")
        return str(out)
    r = _once("play", path, make)
    if not os.path.exists(r): _seen.clear(); return playable(path)
    return r
