#!/usr/bin/env bash
# dist/Tri Fichiers.app -> .dmg (à télécharger) et .zip (mises à jour automatiques)
set -euo pipefail
cd "$(dirname "$0")/.."
ARCH=$(uname -m) # arm64 (puces Apple) ou x86_64 (Intel)
APP="Tri Fichiers.app"
codesign --verify --deep --strict "dist/$APP"
ditto -c -k --keepParent "dist/$APP" "dist/TriFichiers-mac-$ARCH.zip"
if [ -d "dist/Tri Fichiers essai.app" ]; then
  mkdir -p dist/essai
  ditto -c -k --keepParent "dist/Tri Fichiers essai.app" "dist/essai/TriFichiers-mac-$ARCH.zip"
fi
rm -rf build/dmg && mkdir -p build/dmg
ditto "dist/$APP" "build/dmg/$APP"
ln -s /Applications build/dmg/Applications
for essai in 1 2 3; do # hdiutil échoue parfois (« Resource busy ») sur les machines de GitHub
  hdiutil create -volname "Tri Fichiers" -srcfolder build/dmg -ov -format UDZO "dist/TriFichiers-mac-$ARCH.dmg" && break
  [ "$essai" = 3 ] && exit 1
  sleep 5
done
ls -la dist/*.dmg dist/*.zip
