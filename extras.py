"""Finding the beat of a song and the loud moments of a recording, and the tools built on them."""
import math, random, subprocess
from pathlib import Path
from core import *
from core import FFMPEG, NOWIN
from media import AAC, X264, op
from studio import IMG, SHAPES, fit
import media


def pcm(path, rate, start=0, length=None):
    """Mono sound as a stream of numpy blocks."""
    import numpy as np
    p = subprocess.Popen([FFMPEG, "-v", "error", *(["-ss", str(start)] if start else []), "-i", str(path), *(["-t", str(length)] if length else []), "-vn", "-map", "0:a:0", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NOWIN | 0x4000)
    try:
        while b := p.stdout.read(rate * 2 * 10): yield np.frombuffer(b[:len(b) // 2 * 2], np.int16).astype(np.float32) / 32768
    finally: p.kill(); p.stdout.close(); p.wait()


# ---------------------------------------------------------------- the beat
RATE, HOP, WIN = 22050, 256, 1024
FPS = RATE / HOP

def onsets(x):
    """How strongly something new starts at each moment, for all sound and for the bass alone."""
    import numpy as np
    x = np.concatenate([np.zeros(WIN // 2, np.float32), x, np.zeros(WIN, np.float32)]); n = (len(x) - WIN) // HOP; w = np.hanning(WIN).astype(np.float32); f = np.fft.rfftfreq(WIN, 1 / RATE)
    e = np.unique(np.searchsorted(f, np.geomspace(30, 10000, 41))); e = e[e < len(f)]; B = np.empty((n, len(e) - 1), np.float32)
    for a in range(0, n, 4096):  # in pieces, so a long song doesn't need gigabytes
        i = np.arange(a, min(n, a + 4096))[:, None] * HOP + np.arange(WIN); B[a:a + len(i)] = np.add.reduceat(np.abs(np.fft.rfft(x[i] * w, axis=1)), e[:-1], axis=1)
    d = np.maximum(0, np.diff(np.log1p(20 * B), axis=0, prepend=np.log1p(20 * B[:1]))); k = np.ones(int(FPS * .8)) / int(FPS * .8)
    def tidy(v): v = np.maximum(0, v - np.convolve(v, k, "same")); return v / (v.std() or 1)
    return tidy(d.mean(1)), tidy(d[:, :8].mean(1))

def beats(path, start=0, length=None):
    """Returns (beats per minute, beat times in seconds, index of the first bar's first beat)."""
    import numpy as np
    x = list(pcm(path, RATE, start, min(length or 900, 900)))
    if not x: raise UserError(f"{Path(path).name} has no sound in it.")
    x = np.concatenate(x)
    if len(x) < RATE * 3: raise UserError("That's too short to find a beat in. Use at least a few seconds.")
    if np.abs(x).max() < .002: raise UserError("That part is silent.")
    o, low = onsets(x); n = len(o); lag = np.arange(int(FPS * 60 / 210), int(FPS * 60 / 55) + 2)
    F = np.fft.rfft(o, 2 * n); ac = np.fft.irfft(F * np.conj(F))[:n]; at = lambda t: np.interp(t, np.arange(n), ac)
    s = (at(lag) + .5 * at(2 * lag) + .25 * at(4 * lag)) * np.exp(-.5 * (np.log2(60 * FPS / lag / 120) / .75) ** 2); per = float(lag[int(np.argmax(s))])
    fine = np.arange(per - 1, per + 1.01, .02); far = max(1, min(16, int(n / per / 3))); per = float(fine[int(np.argmax(at(fine * far) + at(fine * max(1, far // 2))))])
    # each beat should land on something loud, about one period after the beat before it
    sm = np.convolve(o, np.exp(-.5 * (np.arange(-6, 7) / 2.5) ** 2), "same"); C = sm.copy(); prev = np.full(n, -1); g = np.arange(int(per * .55), int(per * 1.9) + 1); cost = 140 * np.log(g / per) ** 2
    for i in range(int(g[0]), n):
        j = i - g; ok = j >= 0; v = C[j[ok]] - cost[ok]; b = int(np.argmax(v))
        if v[b] > 0: C[i] += v[b]; prev[i] = j[ok][b]
    tail = max(0, n - int(per * 1.2)); i = tail + int(np.argmax(C[tail:])); r = []
    while i >= 0: r.append(i); i = int(prev[i])
    r = np.array(r[::-1])
    if len(r) < 4: raise UserError("There's no steady beat in that.")
    k = np.arange(len(r)); per = float(np.median(r[len(r) // 2:] - r[:len(r) - len(r) // 2]) / (len(r) // 2)); bar = max(range(4), key=lambda q: low[np.clip(r[q::4], 0, n - 1)].mean() if len(r[q::4]) else 0)
    return round(60 * FPS / per, 1), [round(float(v) / FPS, 3) for v in r], bar

def tempo(path):
    b, t, bar = beats(path); return {"bpm": b, "beats": t, "bar": bar}


@op("beatcut", each=False)
def beatcut(job, files, o):
    """Clips and pictures cut to the beat of a song."""
    if not files: raise UserError("Add some clips or pictures first.")
    song = o.get("song")
    if not song: raise UserError("Choose a song to cut to.")
    st = media.secs(o.get("songstart")); inf = probe(song); media.need(inf, "audio", song); want = min(300, float(o.get("length") or 30), inf["duration"] - st)
    if want < 3: raise UserError("The song needs at least 3 seconds after the point where it starts.")
    job.step(.02, "Listening for the beat"); bpm, t, bar = beats(song, st, want + 4) if not o.get("plan") else (0, [0], 0); n = max(1, int(o.get("every") or 2)); fps = 30; F = round(want * fps)
    cut = sorted({0, F} | {round(x * fps) for x in t[bar % n::n]} & set(range(5, F - 4))); L = [b - a for a, b in zip(cut, cut[1:])]
    if len(L) > 400: raise UserError("That's more than 400 cuts. Cut less often, or make it shorter.")
    w, h = SHAPES.get(o.get("ratio"), SHAPES["16:9"]); src = {f: {"still": True} if Path(f).suffix.lower() in IMG else {**probe(f), "still": False} for f in files}
    for f, i in src.items():
        if not i["still"]: media.need(i, "video", f)
    if o.get("plan"):  # the edit the person saw in the preview
        cut = [int(x) for x in o["plan"]["cuts"]]; L = [b - a for a, b in zip(cut, cut[1:])]; F = cut[-1]
        if not L or min(L) < 1 or len(L) > 400 or len(o["plan"]["order"]) != len(L): raise UserError("That edit has too many cuts. Cut less often, or make it shorter.")
    seq = [files[int(x)] for x in o["plan"]["order"]] if o.get("plan") else []; rnd = random.Random(7)
    while len(seq) < len(L):
        r = files[:]
        if o.get("shuffle"):
            rnd.shuffle(r)
            if seq and len(r) > 1 and r[0] == seq[-1]: r.append(r.pop(0))  # never the same clip twice in a row
        seq += r
    seq = seq[:len(L)]; uses = {f: seq.count(f) for f in files}; k = dict.fromkeys(files, 0); lines = []; punch = o.get("pulse", True)
    for q, (f, d) in enumerate(zip(seq, L)):
        i, s = src[f], d / fps; job.step(.05 + .7 * q / len(L), f"Cut {q + 1} of {len(L)}")
        if i["still"]: a = ["-loop", 1, "-framerate", fps, "-t", s + 1, "-i", f]
        else: a = ["-ss", f"{max(0, i['duration'] - s) * (k[f] + .5) / uses[f]:.3f}", "-t", f"{s + .5:.3f}", "-i", f]  # spread over the whole clip, so nothing repeats
        k[f] += 1; z = f",scale=w='2*trunc({w}*(1+0.07*exp(-7*t))/2)':h='2*trunc({h}*(1+0.07*exp(-7*t))/2)':eval=frame,crop={w}:{h}" if punch else ""
        ff(job, [*a, "-filter_complex", f"[0:v:0]setpts=PTS-STARTPTS,{fit(w, h, o.get('fill') or 'crop', 'f')},setsar=1,fps={fps},tpad=stop_mode=clone:stop_duration=30{z},setsar=1,format=yuv420p[v]", "-map", "[v]", "-frames:v", d, "-c:v", "libx264", "-preset", "ultrafast", "-crf", 14, "-g", 30, job.tmp / f"b{q}.mkv"], s, .05 + .7 * q / len(L), .05 + .7 * (q + 1) / len(L)); lines.append(f"file 'b{q}.mkv'")
    (job.tmp / "list.txt").write_text("\n".join(lines), "utf-8"); job.step(note="Adding the song"); dur = F / fps; out = outpath("Video", "Beat cut " + stamp(), ".mp4")
    ff(job, ["-f", "concat", "-safe", 0, "-i", job.tmp / "list.txt", "-ss", st, "-i", song, "-map", "0:v:0", "-map", "1:a:0", "-af", f"apad,afade=t=out:st={max(0, dur - 1.2):.3f}:d=1.2", *X264, *AAC, "-r", fps, "-t", f"{dur:.4f}", out], dur, .76, 1)
    job.data = {"bpm": bpm, "cuts": len(L)}; return [out]


# ---------------------------------------------------------------- loud moments
def moments(job, path, o):
    """Scores every half second against how loud that stretch usually is, and keeps the moments that jump out."""
    import numpy as np
    i = probe(path); media.need(i, "audio", path); D = i["duration"]; R = []; rate, hop = 8000, 800; rest = np.zeros(0, np.float32); done = 0
    for b in pcm(path, rate):
        b = np.concatenate([rest, b]); m = len(b) // hop; R.append(np.sqrt((b[:m * hop].reshape(m, hop) ** 2).mean(1))); rest = b[m * hop:]; done += m * hop / rate; job.step(min(.95, done / max(D, 1)), "Listening for the big moments")
    v = np.concatenate(R) if R else np.zeros(0)
    if len(v) < 20: raise UserError("That's too short to look for highlights in.")
    if v.max() < .002: raise UserError("This recording is silent, so there's nothing to go on.")
    db = 20 * np.log10(np.maximum(v, 1e-4)); sm = np.convolve(np.pad(db, 4, "edge"), np.ones(9) / 9, "valid"); step = 50; w = 450
    usual = np.interp(np.arange(len(sm)), np.arange(0, len(sm), step), [np.median(sm[max(0, k - w):k + w]) for k in range(0, len(sm), step)])
    s = np.maximum(0, sm - usual) + .35 * np.maximum(0, sm - np.percentile(sm, 90)); before, after = float(o.get("before") or 0), float(o.get("after") or 0); gap = int(max(3, (before + after) * .8) * 10); left = s.copy(); top = []
    while len(top) < min(30, int(o.get("count") or 8)):
        k = int(np.argmax(left))
        if left[k] < max(2.5, .22 * s.max()): break
        top.append((k, float(left[k]))); left[max(0, k - gap):k + gap] = 0
    best = max((x[1] for x in top), default=1); n = min(900, len(v)); e = np.linspace(0, len(v), n + 1).astype(int); curve = [float(v[a:max(b, a + 1)].max()) for a, b in zip(e, e[1:])]; hi = max(curve)
    return {"duration": D, "curve": [round(c / hi, 3) for c in curve], "moments": [{"at": round(k / 10, 1), "score": round(x / best * 100)} for k, x in sorted(top)]}


@op("cutlist")
def cutlist(p, src, o):
    """Saves several parts of one video as separate files."""
    r = []; C = o.get("clips") or []
    if not C: raise UserError("Pick at least one moment.")
    for k, c in enumerate(C):
        a, b = float(c["start"]), float(c["end"]); out = outpath("Clips", f"{Path(src).stem} {k + 1:02d}", ".mp4"); snd = probe(src)["audio"]
        p.ff(["-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", src, "-map", "0:v:0", *(["-map", "0:a:0", *AAC] if snd else []), "-vf", media.EVEN, *X264, out], b - a, k / len(C), (k + 1) / len(C)); r.append(out)
    return r
