# build: pyinstaller bluejay.spec
from PyInstaller.utils.hooks import collect_all, collect_submodules
datas, binaries, hidden = [("ui", "ui"), ("icon.ico", ".")], [], ["selftest", "pystray._win32", "comtypes.stream"]
for m in ("winrt", "webview", "pyaudiowpatch", "pypdfium2", "pypdfium2_raw", "segno"):
    d, b, h = collect_all(m); datas += d; binaries += b; hidden += h
hidden += collect_submodules("yt_dlp") + collect_submodules("pycaw")
a = Analysis(["main.py"], pathex=["."], datas=datas, binaries=binaries, hiddenimports=hidden, excludes=["matplotlib", "scipy", "pandas", "torch", "PyQt5", "PyQt6", "PySide6", "IPython", "pytest"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="Bluejay", icon="icon.ico", console=False, upx=False)
COLLECT(exe, a.binaries, a.datas, name="Bluejay", upx=False)
