"""Picture tools. fn(img, options, scale) -> img so the same code drives live previews and full renders."""
import io, math
from pathlib import Path
import numpy as np
from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, ExifTags
from core import *

Image.MAX_IMAGE_PIXELS = 300_000_000
FX, MULTI = {}, {}
FONTS = {"bold": "bahnschrift.ttf", "impact": "impact.ttf", "plain": "segoeui.ttf", "mono": "consolab.ttf", "script": "segoeprb.ttf"}


def fx(n):
    def d(f): FX[n] = f; return f
    return d


def multi(n):
    def d(f): MULTI[n] = f; return f
    return d


def font(k, size):
    for f in (FONTS.get(k, FONTS["bold"]), "arialbd.ttf"):
        try: return ImageFont.truetype("C:/Windows/Fonts/" + f, max(6, int(size)))
        except OSError: pass
    return ImageFont.load_default(max(6, int(size)))


def load(path):
    try:
        im = Image.open(path); im.load()
    except FileNotFoundError: raise UserError(f"File not found: {Path(path).name}")
    except Exception: raise UserError(f"{Path(path).name} isn't a picture Bluejay can read.")
    im = ImageOps.exif_transpose(im)
    return im.convert("RGBA") if im.mode in ("RGBA", "LA", "P", "PA") else im.convert("RGB")


def rgb(im):
    if im.mode == "RGB": return im
    bg = Image.new("RGB", im.size, "white"); im = im.convert("RGBA"); bg.paste(im, mask=im.getchannel("A")); return bg


def save(im, path, q=92):
    e = Path(path).suffix.lower()
    if e in (".jpg", ".jpeg"): rgb(im).save(path, quality=q, optimize=True, progressive=True)
    elif e in (".webp", ".avif"): im.save(path, quality=q)
    elif e in (".bmp", ".pdf"): rgb(im).save(path)
    elif e == ".ico": im.convert("RGBA").save(path, sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    else: im.save(path)


def num(o, k, d=0.0):
    v = o.get(k)
    return float(v) if v not in (None, "") else float(d)


def color(o, k, d): return ImageColor.getrgb(o.get(k) or d)[:3]


def keep_a(im, f):
    """Apply an RGB-only function while keeping transparency."""
    if im.mode == "RGBA":
        a = im.getchannel("A"); r = f(im.convert("RGB")).convert("RGBA"); r.putalpha(a); return r
    return f(im)


def box(im, o):
    r = o.get("rect") or {"x": 0, "y": 0, "w": 1, "h": 1}; w, h = im.size
    x, y = int(r["x"] * w), int(r["y"] * h)
    return x, y, min(w, max(x + 1, round((r["x"] + r["w"]) * w))), min(h, max(y + 1, round((r["y"] + r["h"]) * h)))


@fx("iconvert")
def _c(im, o, s): return im
@fx("icompress")
def _k(im, o, s): return im

@fx("iresize")
def _r(im, o, s):
    m, W, H = o.get("mode") or "percent", *im.size
    if m == "percent": w, h = W * num(o, "pct", 50) / 100, H * num(o, "pct", 50) / 100
    else:
        w, h = num(o, "w") * s, num(o, "h") * s
        if not w and not h: return im
        if not w: w = W * h / H
        elif not h: h = H * w / W
        elif m == "fit": k = min(w / W, h / H); w, h = W * k, H * k
        elif m == "fill": return ImageOps.fit(im, (max(1, round(w)), max(1, round(h))), Image.LANCZOS)
    if w * h > 2e8: raise UserError("That size is too big.")
    return im.resize((max(1, round(w)), max(1, round(h))), Image.LANCZOS)

@fx("icrop")
def _cr(im, o, s): return im.crop(box(im, o))

@fx("irotate")
def _ro(im, o, s):
    t = str(o.get("turn") or "0")
    im = {"90": lambda: im.transpose(Image.ROTATE_270), "180": lambda: im.transpose(Image.ROTATE_180), "270": lambda: im.transpose(Image.ROTATE_90)}.get(t, lambda: im)()
    if o.get("fliph"): im = ImageOps.mirror(im)
    if o.get("flipv"): im = ImageOps.flip(im)
    a = num(o, "angle")
    return im.convert("RGBA").rotate(-a, Image.BICUBIC, expand=True) if a else im

@fx("iadjust")
def _ad(im, o, s):
    def f(r):
        for k, E in (("brightness", ImageEnhance.Brightness), ("contrast", ImageEnhance.Contrast), ("saturation", ImageEnhance.Color)):
            if num(o, k): r = E(r).enhance(1 + num(o, k) / 100)
        t, sh = num(o, "temp"), num(o, "shadows")
        if t or sh:
            a = np.asarray(r, np.float32) / 255
            if sh: a = np.power(a, 2 ** (-sh / 100))
            if t: a = a * np.array([1 + t / 300, 1, 1 - t / 300], np.float32)
            r = Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))
        return r
    return keep_a(im, f)

def duo(r, a, b):
    g = np.asarray(ImageOps.autocontrast(r.convert("L"), 1), np.float32)[..., None] / 255
    return Image.fromarray((np.array(a) * (1 - g) + np.array(b) * g).astype(np.uint8))

@fx("ifilter")
def _fi(im, o, s):
    k, amt = o.get("look") or "bluejay", num(o, "amount", 100) / 100
    def f(r):
        if k == "bluejay":
            g = np.asarray(ImageOps.autocontrast(r.convert("L"), 1), np.float32) / 255
            out = Image.fromarray(np.stack([np.interp(g, [0, .5, 1], c) for c in ([2, 32, 255], [6, 84, 255], [18, 255, 255])], -1).astype(np.uint8))
        elif k == "bw": out = ImageOps.autocontrast(r.convert("L"), 1).convert("RGB")
        elif k == "sepia": out = ImageOps.colorize(r.convert("L"), "#1c0f04", "#fff1d6", "#a67c52")
        elif k == "invert": out = ImageOps.invert(r)
        elif k == "poster": out = ImageOps.posterize(r, 2)
        elif k == "solar": out = ImageOps.solarize(r, 128)
        elif k == "noir": out = ImageEnhance.Contrast(r.convert("L").convert("RGB")).enhance(1.9)
        elif k == "fade": out = Image.fromarray((np.asarray(ImageEnhance.Color(r).enhance(.7), np.float32) * .78 + 45).astype(np.uint8))
        elif k == "emboss": out = r.filter(ImageFilter.EMBOSS)
        else:  # vivid
            out = ImageEnhance.Contrast(ImageEnhance.Color(r).enhance(1.7)).enhance(1.15)
        return Image.blend(r, out, min(1, amt))
    return keep_a(im, f)

@fx("iduotone")
def _du(im, o, s): return keep_a(im, lambda r: duo(r, color(o, "dark", "#020a2b"), color(o, "light", "#dfe9ff")))

@fx("iblur")
def _bl(im, o, s):
    f = ImageFilter.BoxBlur if o.get("kind") == "box" else ImageFilter.GaussianBlur; r = num(o, "radius", 12) * s
    if o.get("where") == "area":
        b = box(im, o); im = im.copy(); im.paste(im.crop(b).filter(f(r)), b); return im
    if o.get("where") == "edges":
        m = Image.new("L", im.size, 255); ImageDraw.Draw(m).ellipse([im.width * .15, im.height * .12, im.width * .85, im.height * .88], fill=0)
        return Image.composite(im.filter(f(r)), im, m.filter(ImageFilter.GaussianBlur(min(im.size) / 9)))
    return im.filter(f(r))

@fx("ipixel")
def _px(im, o, s):
    n = max(1, num(o, "size", 16) * s); b = box(im, o) if o.get("where") == "area" else (0, 0, *im.size); c = im.crop(b)
    c = c.resize((max(1, round(c.width / n)), max(1, round(c.height / n))), Image.BOX).resize(c.size, Image.NEAREST); im = im.copy(); im.paste(c, b); return im

@fx("isharpen")
def _sh(im, o, s): return keep_a(im, lambda r: r.filter(ImageFilter.UnsharpMask(max(.4, num(o, "radius", 2) * s), int(num(o, "amount", 120)), 2)))

@fx("iround")
def _rd(im, o, s):
    im = im.convert("RGBA")
    if o.get("shape", "circle") == "circle":
        n = min(im.size); im = ImageOps.fit(im, (n, n), Image.LANCZOS, centering=(.5, .4)); r = n / 2
    else: r = min(im.size) * num(o, "radius", 15) / 200
    k = 4 if max(im.size) < 2500 else 2
    m = Image.new("L", (im.width * k, im.height * k)); ImageDraw.Draw(m).rounded_rectangle([0, 0, m.width - 1, m.height - 1], r * k, fill=255)
    m = m.resize(im.size, Image.LANCZOS); im.putalpha(ImageChops.multiply(im.getchannel("A"), m))
    w = num(o, "ring") * s
    if w:
        R = Image.new("L", (im.width * k, im.height * k)); ImageDraw.Draw(R).rounded_rectangle([w * k / 2] * 2 + [R.width - w * k / 2, R.height - w * k / 2], max(0, (r - w / 2) * k), outline=255, width=int(w * k))
        im.paste(Image.new("RGBA", im.size, color(o, "color", "#2f6bff") + (255,)), mask=R.resize(im.size, Image.LANCZOS))
    return im

@fx("iborder")
def _bo(im, o, s):
    w = int(num(o, "width", 40) * s); extra = int(num(o, "bottom") * s)
    out = Image.new("RGB", (im.width + 2 * w, im.height + 2 * w + extra), color(o, "color", "#ffffff")); out.paste(im, (w, w), im if im.mode == "RGBA" else None); return out

@fx("ikey")
def _ke(im, o, s):
    a = np.asarray(im.convert("RGBA")).copy(); d = np.sqrt(((a[..., :3].astype(np.float32) - np.array(color(o, "color", "#ffffff"))) ** 2).sum(-1)); t = num(o, "tol", 40) * 2.2; soft = max(1, num(o, "soft", 15) * 2)
    a[..., 3] = (a[..., 3] * np.clip((d - t) / soft, 0, 1)).astype(np.uint8); return Image.fromarray(a)

@fx("icutout")
def _cu(im, o, s):
    import cv2
    r = rgb(im); k = min(1, 700 / max(r.size)); sm = r.resize((max(8, round(r.width * k)), max(8, round(r.height * k))), Image.BILINEAR); a = np.asarray(sm)[..., ::-1].copy()
    x0, y0, x1, y1 = box(sm, o); pad = 2 if (x1 - x0, y1 - y0) == sm.size else 0
    x0, y0, x1, y1 = x0 + pad, y0 + pad, x1 - pad, y1 - pad
    m = np.zeros(a.shape[:2], np.uint8); cv2.setRNGSeed(7)
    cv2.grabCut(a, m, (x0, y0, max(2, x1 - x0), max(2, y1 - y0)), np.zeros((1, 65)), np.zeros((1, 65)), int(num(o, "passes", 5)), cv2.GC_INIT_WITH_RECT)
    al = np.where((m == 1) | (m == 3), 255, 0).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(al)
    if n > 2:
        big = st[1:, 4].max()
        for j in range(1, n):
            if st[j, 4] < big * .03: al[lab == j] = 0
    al = cv2.morphologyEx(al, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    mask = Image.fromarray(al).resize(r.size, Image.BICUBIC).filter(ImageFilter.GaussianBlur(max(.5, num(o, "soft", 2) * s)))
    bg = o.get("bg") or "clear"; out = r.convert("RGBA"); out.putalpha(mask)
    if bg == "clear": return out
    base = r.filter(ImageFilter.GaussianBlur(24 * s)) if bg == "blur" else Image.new("RGB", r.size, color(o, "color", "#1f4bff")); base.paste(r, mask=mask); return base

def put_text(im, text, size, fill, pos, fnt="bold", stroke=0, alpha=255, stroke_fill=(0, 0, 0), margin=.03):
    im = im.convert("RGBA"); L = Image.new("RGBA", im.size); d = ImageDraw.Draw(L); f = font(fnt, size); lines = []
    for raw in text.split("\n"):
        cur = ""
        for w in raw.split(" "):
            t = (cur + " " + w).strip()
            if cur and d.textlength(t, font=f) > im.width * .94: lines.append(cur); cur = w
            else: cur = t
        lines.append(cur)
    t = "\n".join(lines); b = d.multiline_textbbox((0, 0), t, font=f, stroke_width=stroke, align="center"); w, h = b[2] - b[0], b[3] - b[1]; m = min(im.size) * margin
    x = m if pos[1:] == "l" else im.width - w - m if pos[1:] == "r" else (im.width - w) / 2; y = m if pos[0] == "t" else im.height - h - m if pos[0] == "b" else (im.height - h) / 2
    d.multiline_text((x - b[0], y - b[1]), t, font=f, fill=fill + (alpha,), stroke_width=stroke, stroke_fill=stroke_fill + (alpha,), align="center"); return Image.alpha_composite(im, L)

@fx("iwater")
def _wa(im, o, s):
    t = o.get("text") or ""
    if not t.strip(): return im
    a = int(num(o, "opacity", 50) * 2.55); sz = im.height * num(o, "size", 5) / 100; c = color(o, "color", "#ffffff")
    if o.get("pos") != "tile": return put_text(im, t, sz, c, {"c": "cc"}.get(o.get("pos"), o.get("pos") or "br"), alpha=a)
    im = im.convert("RGBA"); D = int(math.hypot(*im.size)); L = Image.new("RGBA", (D, D)); d = ImageDraw.Draw(L); f = font("bold", sz); w = d.textlength(t, font=f) + sz * 2
    for n, y in enumerate(range(0, D, max(8, int(sz * 3)))):
        x = -w * (n % 2) / 2
        while x < D: d.text((x, y), t, font=f, fill=c + (a,)); x += w
    L = L.rotate(30, Image.BICUBIC); q = ((D - im.width) // 2, (D - im.height) // 2); return Image.alpha_composite(im, L.crop((*q, q[0] + im.width, q[1] + im.height)))

@fx("imeme")
def _me(im, o, s):
    z = im.height * num(o, "size", 11) / 100
    for k, p in (("top", "tc"), ("bottom", "bc")):
        t = o.get(k) or ""
        if t.strip(): im = put_text(im, t.upper() if o.get("caps", True) else t, z, (255, 255, 255), p, "impact", max(1, int(z / 14)))
    return im

@fx("iglitch")
def _gl(im, o, s):
    a = np.asarray(rgb(im)).copy(); n = num(o, "amount", 40) / 100; rng = np.random.default_rng(int(num(o, "seed", 1))); H, W = a.shape[:2]; sh = max(1, int(W * .03 * n))
    a[..., 0] = np.roll(a[..., 0], sh, 1); a[..., 2] = np.roll(a[..., 2], -sh, 1)
    for _ in range(int(6 + 30 * n)): y = rng.integers(0, H); h = int(rng.integers(1, max(2, H // 18))); a[y:y + h] = np.roll(a[y:y + h], int(rng.normal(0, W * .09 * n)), 1)
    if o.get("lines", True): p = max(2, int(4 * s)); a[::p] = (a[::p] * .72).astype(np.uint8)
    return Image.fromarray(a)

@fx("idither")
def _di(im, o, s):
    n = max(1, round(num(o, "size", 3) * s)); r = rgb(im); g = r.resize((max(1, r.width // n), max(1, r.height // n)), Image.BOX); m = o.get("palette") or "bluejay"
    pals = {"bw": ["#000000", "#ffffff"], "bluejay": ["#02060f", "#0b2a8f", "#2f6bff", "#ffffff"], "gameboy": ["#0f380f", "#306230", "#8bac0f", "#9bbc0f"]}
    if m == "full": q = g.quantize(16, dither=Image.FLOYDSTEINBERG)
    else:
        p = Image.new("P", (1, 1)); c = [v for h in pals[m] for v in ImageColor.getrgb(h)]; p.putpalette((c * 256)[:768]); q = ImageOps.autocontrast(g.convert("L")).convert("RGB").quantize(palette=p, dither=Image.FLOYDSTEINBERG)
    return q.convert("RGB").resize((g.width * n, g.height * n), Image.NEAREST)

@fx("isketch")
def _sk(im, o, s):
    g = rgb(im).convert("L"); b = ImageOps.invert(g).filter(ImageFilter.GaussianBlur(max(1, num(o, "detail", 12) * s))); A, B = np.asarray(g, np.float32), np.asarray(b, np.float32)
    r = np.power(np.clip(A * 255 / np.maximum(1, 255 - B), 0, 255) / 255, 1 + num(o, "dark", 40) / 25)[..., None]; i, p = np.array(color(o, "ink", "#0b1e5b")), np.array(color(o, "paper", "#ffffff")); return Image.fromarray((i * (1 - r) + p * r).astype(np.uint8))

@fx("ishot")
def _ss(im, o, s):
    im = im.convert("RGBA"); p = int(max(im.size) * num(o, "pad", 8) / 100); r = num(o, "radius", 14) * s; W, H = im.width + 2 * p, im.height + 2 * p
    c = {"deep": ("#02060f", "#1f4bff"), "ice": ("#ffffff", "#8fb2ff"), "ink": ("#000000", "#16213f"), "blue": ("#1f4bff", "#1f4bff"), "own": (o.get("c1") or "#02060f", o.get("c2") or "#2f6bff")}[o.get("bg") or "deep"]
    A, B = (np.array(ImageColor.getrgb(x)[:3], np.float32) for x in c); t = (np.linspace(0, 1, W)[None] + np.linspace(0, 1, H)[:, None])[..., None] / 2; bg = Image.fromarray((A * (1 - t) + B * t).astype(np.uint8)).convert("RGBA")
    k = 3; m = Image.new("L", (im.width * k, im.height * k)); ImageDraw.Draw(m).rounded_rectangle([0, 0, m.width - 1, m.height - 1], r * k, fill=255); m = m.resize(im.size, Image.LANCZOS)
    sh = Image.new("L", bg.size); sh.paste(m, (p, p + int(p * .22))); sh = sh.filter(ImageFilter.GaussianBlur(max(1, p * .35))).point(lambda v: int(v * num(o, "shadow", 60) / 100)); bg.paste((0, 0, 0, 255), (0, 0), sh)
    im.putalpha(ImageChops.multiply(im.getchannel("A"), m)); bg.alpha_composite(im, (p, p)); return bg.convert("RGB")

@fx("ienlarge")
def _en(im, o, s):
    k = num(o, "factor", 2)
    if s < 1: return im
    if im.width * im.height * k * k > 1.6e8: raise UserError("That would be over 160 megapixels. Use a smaller factor.")
    r = im.resize((int(im.width * k), int(im.height * k)), Image.NEAREST if o.get("mode") == "pixel" else Image.LANCZOS); return r if o.get("mode") == "pixel" else keep_a(r, lambda q: q.filter(ImageFilter.UnsharpMask(1.1 * k, int(num(o, "crisp", 80)), 2)))

@fx("ivignette")
def _vi(im, o, s):
    def f(r):
        y, x = np.ogrid[-1:1:r.height * 1j, -1:1:r.width * 1j]; v = 1 - np.clip((np.sqrt(x * x + y * y) - .35) / 1.06, 0, 1) ** 1.5 * num(o, "amount", 60) / 100; return Image.fromarray((np.asarray(r) * v[..., None]).astype(np.uint8))
    return keep_a(im, f)

@fx("igrain")
def _gr(im, o, s):
    def f(r): a = np.asarray(r, np.float32); n = np.random.default_rng(3).normal(0, num(o, "amount", 20), a.shape[:2] + ((3,) if o.get("colour") else (1,))); return Image.fromarray(np.clip(a + n, 0, 255).astype(np.uint8))
    return keep_a(im, f)

@fx("istrip")
def _st(im, o, s): return im


def preview(path, name, o, size=900):
    im = load(path); W, H = im.size; s = min(1, size / max(W, H))
    if s < 1: im = im.resize((max(1, round(W * s)), max(1, round(H * s))), Image.LANCZOS)
    r = FX[name](im, o, s if s < 1 or name != "ienlarge" else .999); b = io.BytesIO(); r.save(b, "PNG", compress_level=1); return b.getvalue()


SUFFIX = {"iconvert": "", "icompress": " small", "iresize": " resized", "icrop": " crop", "icutout": " cutout", "istrip": " clean", "ienlarge": " large"}
ALPHA = {"icutout", "ikey", "iround"}


def run(job, name, files, o):
    if not files: raise UserError("Add a picture first.")
    outs = []
    for n, f in enumerate(files):
        job.step(n / len(files), Path(f).name if len(files) > 1 else "")
        im = load(f); fm = (o.get("format") or "").lower(); src = Path(f).suffix.lower()
        ext = "." + fm if fm and fm != "same" else src if src in (".png", ".jpg", ".jpeg", ".webp", ".bmp") else ".png"
        if (name in ALPHA and (o.get("bg") or "clear") == "clear" or (name == "irotate" and num(o, "angle"))) and ext in (".jpg", ".jpeg", ".bmp"): ext = ".png"
        r = FX[name](im, o, 1.0)
        if name == "icompress": outs.append(squeeze(r, f, o)); continue
        p = outpath("Images", Path(f).stem + SUFFIX.get(name, " " + name[1:]), ext); save(r, p, int(num(o, "quality", 92))); outs.append(p)
    return outs


def squeeze(im, f, o):
    fm = o.get("format") or "jpg"; kb = num(o, "kb"); im = rgb(im); p = outpath("Images", Path(f).stem + " small", "." + fm)
    enc = lambda q, m: (b := io.BytesIO(), m.save(b, "JPEG" if fm == "jpg" else "WEBP", quality=q, **({"optimize": True} if fm == "jpg" else {})))[0].getvalue()
    if not kb: p.write_bytes(enc(int(num(o, "quality", 70)), im)); return p
    m = im
    while True:
        lo, hi, best = 8, 95, None
        while lo <= hi:
            q = (lo + hi) // 2; d = enc(q, m)
            if len(d) <= kb * 1024: best, lo = d, q + 1
            else: hi = q - 1
        if best and lo > 28 or best and max(m.size) < 200: p.write_bytes(best); return p
        if max(m.size) < 24: raise UserError("That target is too small for a picture.")
        m = m.resize((max(1, int(m.width * .8)), max(1, int(m.height * .8))), Image.LANCZOS)


@multi("icollage")
def collage(job, files, o):
    if len(files) < 2: raise UserError("Add at least two pictures.")
    ims = [rgb(load(f)) for f in files]; n = len(ims); c = int(num(o, "cols")) or math.ceil(math.sqrt(n)); g = int(num(o, "gap", 16)); T = int(num(o, "tile", 600)); bg = color(o, "color", "#02060f")
    if o.get("layout") == "strip": hs = [i.resize((max(1, round(i.width * T / i.height)), T), Image.LANCZOS) for i in ims]; W, H = sum(i.width for i in hs) + g * (n + 1), T + 2 * g; pts, x = [], g
    if o.get("layout") == "strip":
        for i in hs: pts.append((i, (x, g))); x += i.width + g
    else: c = min(c, n); W, H = c * T + (c + 1) * g, math.ceil(n / c) * T + (math.ceil(n / c) + 1) * g; pts = [(ImageOps.fit(i, (T, T), Image.LANCZOS), (g + k % c * (T + g), g + k // c * (T + g))) for k, i in enumerate(ims)]
    if W * H > 2e8: raise UserError("That collage is too big. Use a smaller tile.")
    out = Image.new("RGB", (W, H), bg)
    for i, at in pts: out.paste(i, at)
    p = outpath("Images", "collage " + stamp(), ".png"); save(out, p); return [p]

@multi("ipdf")
def topdf(job, files, o):
    if not files: raise UserError("Add some pictures.")
    ims = [rgb(load(f)) for f in files]
    if (o.get("page") or "fit") == "a4":
        pg = []
        for i in ims: W, H = (1654, 2339) if i.height >= i.width else (2339, 1654); P = Image.new("RGB", (W, H), "white"); i = ImageOps.contain(i, (W - 120, H - 120), Image.LANCZOS); P.paste(i, ((W - i.width) // 2, (H - i.height) // 2)); pg.append(P)
        ims = pg
    p = outpath("Documents", Path(files[0]).stem, ".pdf"); ims[0].save(p, save_all=True, append_images=ims[1:], resolution=200 if o.get("page") == "a4" else 100); return [p]

@multi("isplit")
def split(job, files, o):
    if not files: raise UserError("Add a picture first.")
    im = load(files[0]); c, r = max(1, int(num(o, "cols", 3))), max(1, int(num(o, "rows", 3)))
    if c * r > 400: raise UserError("Keep it to 400 pieces or fewer.")
    d = outpath("Images", Path(files[0]).stem + " tiles", ""); d.mkdir()
    for y in range(r):
        for x in range(c): im.crop((im.width * x // c, im.height * y // r, im.width * (x + 1) // c, im.height * (y + 1) // r)).save(d / f"{y+1}-{x+1}.png")
    return [d]

@multi("iico")
def ico(job, files, o):
    if not files: raise UserError("Add a picture first.")
    outs = []
    for f in files:
        im = load(f).convert("RGBA"); n = max(im.size); sq = Image.new("RGBA", (n, n)); sq.paste(im, ((n - im.width) // 2, (n - im.height) // 2)); sq = sq.resize((256, 256), Image.LANCZOS)
        p = outpath("Images", Path(f).stem, ".ico"); save(sq, p); outs.append(p)
        if o.get("pngs"):
            d = outpath("Images", Path(f).stem + " icons", ""); d.mkdir(); [sq.resize((s, s), Image.LANCZOS).save(d / f"icon-{s}.png") for s in (16, 32, 48, 64, 128, 180, 192, 256)]; outs.append(d)
    return outs

@multi("idiff")
def diff(job, files, o):
    if len(files) != 2: raise UserError("Add exactly two pictures.")
    a, b = (rgb(load(f)) for f in files); same = a.size == b.size
    if not same: b = b.resize(a.size, Image.LANCZOS)
    d = np.asarray(ImageChops.difference(a, b)).max(-1); hit = d > num(o, "tol", 12); base = np.asarray(a.convert("L").convert("RGB"), np.float32) * .35; base[hit] = (47, 107, 255); p = outpath("Images", "difference " + stamp(), ".png"); Image.fromarray(base.astype(np.uint8)).save(p)
    job.data = {"text": f"{hit.mean()*100:.2f}% of pixels differ" + ("" if same else " (sizes differed, so the second was scaled to match)")}; return [p]

@multi("isprite")
def sprite(job, files, o):
    if len(files) < 2: raise UserError("Add at least two frames.")
    ims = [load(f).convert("RGBA") for f in files]; w, h = max(i.width for i in ims), max(i.height for i in ims); c = min(int(num(o, "cols")) or math.ceil(math.sqrt(len(ims))), len(ims)); out = Image.new("RGBA", (c * w, math.ceil(len(ims) / c) * h)); 
    for k, i in enumerate(ims): out.paste(i, (k % c * w, k // c * h))
    p = outpath("Images", "sprites " + stamp(), ".png"); out.save(p); return [p]

@multi("ianim")
def anim(job, files, o):
    if len(files) < 2: raise UserError("Add at least two pictures.")
    a = load(files[0]).convert("RGBA"); k = min(1, num(o, "width", 600) / a.width); size = (max(1, round(a.width * k)), max(1, round(a.height * k))); fr = [ImageOps.pad(load(f).convert("RGB"), size, Image.LANCZOS, color="black") for f in files]
    if o.get("bounce"): fr += fr[-2:0:-1]
    p = outpath("Images", "animation " + stamp(), ".gif"); fr[0].save(p, save_all=True, append_images=fr[1:], duration=int(num(o, "ms", 200)), loop=0, disposal=2); return [p]


# ---- readers -------------------------------------------------------
def info(path):
    try: im = Image.open(path)
    except Exception: raise UserError(f"{Path(path).name} isn't a picture Bluejay can read.")
    st = Path(path).stat(); ex = {}
    try:
        e = im.getexif()
        for k, v in {**dict(e), **dict(e.get_ifd(0x8769))}.items():
            n = ExifTags.TAGS.get(k, str(k))
            if isinstance(v, bytes) or n in ("ExifOffset", "MakerNote", "GPSInfo"): continue
            ex[n] = str(v)[:160]
        g = e.get_ifd(0x8825)
        if g.get(2) and g.get(4): dg = lambda t, r: round(float(t[0] + t[1] / 60 + t[2] / 3600) * (-1 if r in "SW" else 1), 6); ex["Location"] = f"{dg(g[2], g.get(1, 'N'))}, {dg(g[4], g.get(3, 'E'))}"
    except Exception: pass
    g = math.gcd(*im.size)
    return {"File": Path(path).name, "Size": f"{im.width} × {im.height}", "Megapixels": f"{im.width*im.height/1e6:.2f}", "Ratio": f"{im.width//g}:{im.height//g}", "Format": im.format, "Colour mode": im.mode, "Frames": getattr(im, "n_frames", 1), "Bytes": st.st_size, **ex}


def palette(path, n=8):
    im = rgb(load(path)); im.thumbnail((240, 240)); q = im.quantize(int(n), kmeans=2); p = q.getpalette(); tot = im.width * im.height
    return [{"hex": "#%02x%02x%02x" % tuple(p[i * 3:i * 3 + 3]), "share": round(c / tot, 4)} for c, i in sorted(q.getcolors(), reverse=True)]


def ascii_art(path, cols=100, ramp="soft", inv=False):
    g = rgb(load(path)).convert("L"); c = max(10, min(300, int(cols))); r = max(1, int(g.height / g.width * c * .5)); a = np.asarray(ImageOps.autocontrast(g.resize((c, r), Image.LANCZOS)))
    s = {"soft": " .:-=+*#%@", "blocks": " ░▒▓█", "dense": " .'`^\",:;Il!i><~+_-?][}{1)(|/tfjrxnuvczXYUJCLQ0OZmwqpdbkhao*#MW&8%B@$"}[ramp]; s = s[::-1] if inv else s
    return "\n".join("".join(s[v * (len(s) - 1) // 255] for v in row.tolist()).rstrip() for row in a)


def read_qr(im):
    import cv2
    a = np.asarray(rgb(im))[..., ::-1].copy(); d = cv2.QRCodeDetector()
    for k in (1, 2, .5):
        b = a if k == 1 else cv2.resize(a, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
        if max(b.shape) > 6000: continue
        ok, t, *_ = d.detectAndDecodeMulti(b); t = [x for x in (t or []) if x]
        if t: return t
    return []
