#!/usr/bin/env bash
# dist/installee -> dist/TriFichiers-linux-x86_64.AppImage (et dist/essai/ pour l'essai de mise à jour)
set -euo pipefail
cd "$(dirname "$0")/.."
NAME=TriFichiers-linux-x86_64.AppImage
TOOL=build/appimagetool
if [ ! -x "$TOOL" ]; then
  curl -fsSL -o "$TOOL" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x "$TOOL"
fi

make_image() { # dossier construit, fichier à créer
  local dir="build/AppDir"
  rm -rf "$dir" && mkdir -p "$dir/usr/lib" "$(dirname "$2")"
  cp -a "$1" "$dir/usr/lib/trifichiers"
  cp assets/icon.png "$dir/trifichiers.png"
  ln -s trifichiers.png "$dir/.DirIcon"
  ln -s usr/lib/trifichiers/TriFichiers "$dir/AppRun"
  cat > "$dir/trifichiers.desktop" <<'FIN'
[Desktop Entry]
Type=Application
Name=Tri Fichiers
Comment=Trier ses fichiers un par un
Exec=TriFichiers
Icon=trifichiers
Categories=Utility;
Terminal=false
FIN
  ARCH=x86_64 "$TOOL" --appimage-extract-and-run --no-appstream "$dir" "$2"
  chmod +x "$2"
}

make_image dist/installee "dist/$NAME"
if [ -d dist/installee-essai ]; then make_image dist/installee-essai "dist/essai/$NAME"; fi
ls -la dist/*.AppImage
