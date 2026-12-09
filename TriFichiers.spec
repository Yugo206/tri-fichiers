# Construction du .exe portable : pyinstaller TriFichiers.spec
import os

import ffpyplayer
from PyInstaller.utils.hooks import collect_all, collect_data_files

datas = [("assets", "assets")]
binaries = []
hiddenimports = []
for package in ("pypdfium2", "pypdfium2_raw", "pillow_heif", "ffpyplayer"):
    try:
        d, b, h = collect_all(package)
    except Exception:
        continue
    datas += d
    binaries += b
    hiddenimports += h
datas += collect_data_files("sv_ttk")

# DLL de FFmpeg et SDL : ffpyplayer les cherche dans <sys.prefix>/share/ffpyplayer/<lib>/bin
for folder in ffpyplayer.dep_bins:
    lib = os.path.basename(os.path.dirname(folder))
    for name in os.listdir(folder):
        if name.lower().endswith(".dll"):
            binaries.append((os.path.join(folder, name), os.path.join("share", "ffpyplayer", lib, "bin")))

a = Analysis(
    ["main.py"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "matplotlib", "numpy"],
)
pyz = PYZ(a.pure)
splash = Splash("assets/splash.png", binaries=a.binaries, datas=a.datas, text_pos=None, minify_script=True)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    splash,
    splash.binaries,
    name="TriFichiers",
    icon="assets/icon.ico",
    console=False,
    upx=False,
)
