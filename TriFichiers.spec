# pyinstaller TriFichiers.spec construit, à partir d'une seule analyse :
#   dist/TriFichiers.exe   version portable (un seul fichier, se décompresse à chaque lancement)
#   dist/installee/        version installée (déjà décompressée), reprise par l'installateur
#   dist/installee-essai/  seulement avec TRIFICHIERS_ESSAI=1 : fausse version 999.0.0 qui sert
#                          à essayer la mise à jour avant de publier
# Sous Linux : seulement le(s) dossier(s) installee, mis ensuite en AppImage (installer/linux.sh).
# Sous macOS : dist/Tri Fichiers.app et dist/Tri Fichiers essai.app (installer/mac.sh).
import os
import re
import sys

import ffpyplayer
from PyInstaller.utils.hooks import collect_all, collect_data_files

with open(os.path.join(SPECPATH, "trifichiers", "__init__.py"), encoding="utf-8") as fh:
    VERSION = re.search(r'__version__ = "([^"]+)"', fh.read()).group(1)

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
media_dlls = {}
for folder in ffpyplayer.dep_bins:
    lib = os.path.basename(os.path.dirname(folder))
    for name in os.listdir(folder):
        if name.lower().endswith(".dll"):
            target = os.path.join("share", "ffpyplayer", lib, "bin")
            binaries.append((os.path.join(folder, name), target))
            media_dlls[name.lower()] = os.path.normcase(os.path.join(target, name))

a = Analysis(
    ["main.py"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "matplotlib", "numpy"],
)


def duplicate(entry):
    """PyInstaller ajoute de lui-même une 2e copie de ces DLL à la racine (60 Mo pour rien)."""
    wanted = media_dlls.get(os.path.basename(entry[0]).lower())
    return wanted is not None and os.path.normcase(entry[0]) != wanted


for entry in filter(duplicate, a.binaries):
    print("DLL en double retirée :", entry[0])
a.binaries = [entry for entry in a.binaries if not duplicate(entry)]

pyz = PYZ(a.pure)
WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"
options = dict(name="TriFichiers", icon="assets/icon.ico" if WINDOWS else "assets/icon.png", console=False, upx=False)
splash = []  # écran de chargement : utile seulement sous Windows (impossible sous macOS)
if WINDOWS:
    image = Splash("assets/splash.png", binaries=a.binaries, datas=a.datas, text_pos=None, minify_script=True)
    splash = [image]
    EXE(pyz, a.scripts, a.binaries, a.datas, image, image.binaries, **options)


def own_files(version):
    """La fausse version doit se croire plus récente : c'est elle qui ouvre « Quoi de neuf ? » après l'échange."""
    if version == VERSION:
        return []
    source = os.path.join(workpath, "version_essai.txt")
    with open(source, "w", encoding="ascii") as fh:
        fh.write(version)
    return [(os.path.join("assets", "version_essai.txt"), source, "DATA")]


def mac_app(folder, version):
    why = "Pour afficher et trier les fichiers du dossier que tu as choisi."
    exe = EXE(pyz, a.scripts, exclude_binaries=True, **options)
    files = COLLECT(exe, a.binaries, a.datas, own_files(version), name=folder, upx=False)
    BUNDLE(files, name="Tri Fichiers.app" if version == VERSION else "Tri Fichiers essai.app", icon="assets/icon.png",
           bundle_identifier="io.github.yugo206.trifichiers", version=version, info_plist={
               "CFBundleDisplayName": "Tri Fichiers", "CFBundleVersion": version,
               "CFBundleDevelopmentRegion": "fr", "NSHighResolutionCapable": True,
               "NSDesktopFolderUsageDescription": why, "NSDocumentsFolderUsageDescription": why,
               "NSDownloadsFolderUsageDescription": why, "NSRemovableVolumesUsageDescription": why,
               "NSNetworkVolumesUsageDescription": why,
               # dossier glissé sur l'icône
               "CFBundleDocumentTypes": [{"CFBundleTypeName": "Dossier", "CFBundleTypeRole": "Viewer",
                                          "LSHandlerRank": "None", "LSItemContentTypes": ["public.folder"]}],
           })


def installed(folder, version):
    if MAC:
        return mac_app(folder, version)
    exe = EXE(pyz, a.scripts, *splash, exclude_binaries=True, contents_directory=f"bin-{version}", **options)
    COLLECT(exe, a.binaries, a.datas, own_files(version), *(s.binaries for s in splash), name=folder, upx=False)


installed("installee", VERSION)
if os.environ.get("TRIFICHIERS_ESSAI"):
    installed("installee-essai", "999.0.0")
