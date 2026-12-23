"""Ship an update:  python release.py 1.1.0 "What's new in this version"

Builds the app, tests it, makes the installer, pushes the code and publishes the release.
Everyone's Tanto then offers the update. Needs Python 3.13, Inno Setup 6 and the GitHub CLI (gh), signed in.
Add --yes to skip the question."""
import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WORK = Path(tempfile.gettempdir()) / "tanto-build"  # a short path: the installer builder can't open very long ones
IDLE = 0x40  # run in the background so the PC stays usable


def run(*a, **k):
    r = subprocess.run([str(x) for x in a], creationflags=IDLE, capture_output=True, text=True, encoding="utf-8", errors="replace", **k)
    if r.returncode: raise SystemExit(f"\nStopped at: {' '.join(str(x) for x in a[:4])}\n{(r.stdout + r.stderr)[-1500:]}")
    return r.stdout.strip()


def git(*a): return run("git", "-C", ROOT, *a)


def tool(name, *places):
    p = shutil.which(name) or next((p for p in map(os.path.expandvars, places) if os.path.exists(p)), None)
    return p or sys.exit(f"{name} isn't installed.")


def build(version):
    """Returns the finished, tested installer."""
    py = WORK / "venv/Scripts/python.exe"
    if not py.exists(): print("Setting up the build tools (first time only)"); run(sys.executable, "-m", "venv", WORK / "venv")
    run(py, "-m", "pip", "install", "-q", "-U", "-r", ROOT / "requirements.txt")
    src = WORK / "src"; shutil.rmtree(src, True); src.mkdir(parents=True)
    for f in git("ls-files", "-co", "--exclude-standard").splitlines():
        if (ROOT / f).is_file(): (src / f).parent.mkdir(parents=True, exist_ok=True); shutil.copy(ROOT / f, src / f)
    env = {**os.environ, "PYTHONNOUSERSITE": "1"}
    print("Building the app"); run(py, "-m", "PyInstaller", "--noconfirm", "--log-level", "ERROR", "tanto.spec", cwd=src, env=env)
    print("Testing it"); out = WORK / "test.json"; out.unlink(missing_ok=True)
    subprocess.run([str(src / "dist/Tanto/Tanto.exe"), "--selftest", str(out)], env={**env, "TANTO_HOME": str(WORK / "home")}, timeout=240, creationflags=IDLE)
    bad = [k for k, v in json.loads(out.read_text("utf-8")).items() if not v["ok"]]
    if bad: raise SystemExit("The built app failed its self-test: " + ", ".join(bad))
    print("Making the installer"); iscc = tool("ISCC", r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe", r"%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe", r"%ProgramFiles%\Inno Setup 6\ISCC.exe")
    run(iscc, "/Qp", f"/DVersion={version}", "installer.iss", cwd=src); return src / "Output/Tanto-Setup.exe"


def main():
    args = [a for a in sys.argv[1:] if a != "--yes"]
    if len(args) != 2 or not re.fullmatch(r"\d+\.\d+\.\d+", args[0]): sys.exit(__doc__)
    new, notes = args; f = ROOT / "update.py"; before = f.read_text("utf-8")
    old = re.search(r'^VERSION = "([\d.]+)"', before, re.M)[1]; repo = re.search(r'^REPO = "([^"]+)"', before, re.M)[1]
    gh = tool("gh", r"%LOCALAPPDATA%\Programs\gh\gh.exe", r"%ProgramFiles%\GitHub CLI\gh.exe"); num = lambda v: tuple(map(int, v.split(".")))
    if git("tag", "-l", "v" + new): sys.exit(f"v{new} already exists. Pick a higher number.")
    if num(new) < num(old): sys.exit(f"{new} is older than {old}.")
    print(f"Tanto {old} -> {new}\n{git('status', '--short') or 'No files changed besides the version.'}")
    if "--yes" not in sys.argv and input("Publish this for everyone? [y/N] ").strip().lower() != "y": sys.exit("Stopped. Nothing was changed.")
    f.write_text(before.replace(f'VERSION = "{old}"', f'VERSION = "{new}"', 1), "utf-8", newline="\n")
    try: setup = build(new)
    except BaseException: f.write_text(before, "utf-8", newline="\n"); raise
    publish(new, notes, setup, repo, gh)


def publish(new, notes, setup, repo, gh):
    print("Publishing"); git("add", "-A")
    if git("status", "--porcelain"): git("commit", "-m", f"Tanto {new}")
    git("tag", "-a", "v" + new, "-m", notes); git("push", "origin", "HEAD", "v" + new)
    old = [setup.with_name(n) for n in ("Bluejay-Setup.exe", "HADAL-Setup.exe")]  # versions before 2.0.0 look for these names
    for o in old: shutil.copy(setup, o)
    print(run(gh, "release", "create", "v" + new, setup, *old, "--repo", repo, "--title", f"Tanto {new}", "--notes", notes, "--verify-tag"))
    print("Done. Everyone's Tanto will offer it.")


if __name__ == "__main__": main()
