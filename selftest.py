"""Tanto.exe --selftest result.json : checks that every bundled part works, without a window, sound or screen capture."""
import json, os, sys, time, traceback, urllib.request


def run(out):
    os.environ["TANTO_QUIET"] = "1"
    import psutil; psutil.Process().nice(64)
    from PIL import Image, ImageDraw
    import auto, core, extras, images, media, net, server, system, capture as C
    res = {}

    def check(name, fn):
        t = time.time()
        try: v = fn(); res[name] = {"ok": v is not False, "secs": round(time.time() - t, 2), "got": str(v)[:120]}
        except Exception: res[name] = {"ok": False, "got": traceback.format_exc()[-700:]}

    def job(tool, files, opts):
        v = server.run_tool(tool, files, opts)
        for _ in range(400):
            j = server.jobs[v["id"]].view()
            if j["status"] != "running": break
            time.sleep(.05)
        if j["status"] != "done": raise RuntimeError(f"{tool}: {j['error']}")
        return j["outputs"][0]["path"] if j["outputs"] else True

    def clicks():
        """30 seconds at 120 beats a minute, with one loud burst 20 seconds in"""
        import wave, numpy as np
        r = 22050; x = np.random.default_rng(1).normal(0, .002, r * 30); hit = np.exp(-np.arange(2200) / 300) * np.sin(np.arange(2200) * .02)
        for k in range(60): x[k * r // 2:k * r // 2 + 2200] += .12 * hit
        x[r * 20:r * 21] += np.random.default_rng(2).normal(0, .3, r); f = str(core.TMP / "self.wav")
        with wave.open(f, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(r); w.writeframes((np.clip(x, -1, 1) * 32000).astype("<i2").tobytes())
        return f
    im = Image.new("RGB", (640, 200), "white"); ImageDraw.Draw(im).text((20, 60), "Tanto reads 42", fill="black", font=images.font("plain", 48)); pic = str(core.TMP / "self.png"); im.save(pic)
    _, url = server.serve(0); base, key = url.split("?")[0], url.split("k=")[1]

    def ui():
        n = 0
        for f in ("", "app.css", "core.js", "text.js", "tools.js", "live.js", "play.js", "auto.js", "studio.js", "more.js", "shell.js", "icon.png"):
            r = urllib.request.urlopen(base + f + ("" if f else "?k=" + key), timeout=5); n += len(r.read())
        return n
    check("version", lambda: server.update.VERSION)
    check("interface", ui)
    check("ffmpeg", lambda: core.FFMPEG or False)
    check("read text", lambda: "Tanto" in C.ocr(im) or False)
    check("speech", lambda: job("tts", [], {"text": "Hello"}))
    check("pictures", lambda: job("iresize", [pic], {"width": 200}))
    check("pdf", lambda: job("pdfturn", [job("ipdf", [pic, pic], {})], {"pages": "1"}))
    check("pdf lock", lambda: job("pdflock", [job("ipdf", [pic], {})], {"password": "x"}))
    check("video", lambda: job("gif", [job("slideshow", [pic, pic], {"secs": 1})], {}))
    check("pdf pages", lambda: (lambda p: job("pdfpages", [p], {"order": [[0, 1, 90], [0, 0, 0]]}) and system.pdf_count(p)["pages"] == 2 and len(system.pdf_thumb(p, 0)) > 500)(job("ipdf", [pic, pic], {})))
    check("tempo", lambda: abs(extras.tempo(clicks())["bpm"] - 120) < 1)
    check("highlights", lambda: any(19 < m["at"] < 22 for m in extras.moments(type("J", (), {"step": lambda *a: None})(), clicks(), {})["moments"]))
    check("qr", lambda: images.read_qr(images.load(net.qr_file({"text": "tanto"}))) == ["tanto"])
    check("zip", lambda: job("zip", [pic], {}))
    check("recipe", lambda: (lambda j: ([time.sleep(.05) for _ in range(400) if j.status == "running"], j.error or len(j.outputs))[1] == 1)(auto.recipe_run([pic], [{"tool": "iresize", "opts": {"pct": 50}}, {"tool": "iconvert", "opts": {"format": "webp"}}], "Test")))
    check("graphics load", lambda: auto._Gpu().ok)
    check("sound outputs", lambda: isinstance(auto.outputs(), list))
    check("stats", system.stats)
    check("specs", system.specs)
    check("mixer", C.mixer)
    check("monitors", lambda: len(C.monitors()) - 1)
    check("screen", lambda: bool(__import__("mss")))
    check("sound capture", lambda: __import__("pyaudiowpatch").PyAudio().get_default_wasapi_loopback()["name"])
    check("downloader", lambda: __import__("yt_dlp").version.__version__)
    check("window", lambda: bool(__import__("webview.platforms.winforms")))
    check("tray", lambda: bool(__import__("pystray").Icon))
    check("overlay", lambda: __import__("tkinter").Tcl().eval("info patchlevel"))
    with open(out, "w", encoding="utf-8") as f: json.dump(res, f, indent=1)
    os._exit(0 if all(v["ok"] for v in res.values()) else 1)
