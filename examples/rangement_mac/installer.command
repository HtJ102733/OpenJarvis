#!/bin/bash
# Double-cliquez sur ce fichier pour installer « Rangement » dans vos Applications.
set -e
cd "$(dirname "$0")"

if ! /usr/bin/python3 -c "import sys; assert sys.version_info >= (3, 9)" 2>/dev/null; then
  echo "Python 3 n'est pas encore installé. macOS va proposer de l'installer"
  echo "(« Outils de ligne de commande »). Acceptez, puis relancez ce fichier."
  xcode-select --install 2>/dev/null || true
  read -n 1 -s -r -p "Appuyez sur une touche pour fermer…"
  exit 1
fi

if ! cat organizer.py app.py ui.html >/dev/null 2>&1; then
  echo ""
  echo "❌ macOS empêche le Terminal de lire ce dossier."
  echo "   Réglages Système → Confidentialité et sécurité → Accès complet au disque"
  echo "   → activez l'interrupteur de Terminal."
  echo "   Puis quittez le Terminal (⌘Q) et relancez l'installation."
  exit 1
fi

APP="$HOME/Applications/Rangement.app"
pkill -f "Rangement.app/Contents/Resources/app.py" 2>/dev/null || true
rm -f "$HOME/.rangement/port"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp organizer.py app.py ui.html "$APP/Contents/Resources/"

# macOS n'autorise l'accès aux dossiers (Bureau, Téléchargements…) qu'aux
# applications approuvées : on passe donc par le Terminal, qui a l'autorisation.
cat > "$APP/Contents/Resources/Rangement.command" <<'SH'
#!/bin/bash
clear
echo "🗂️  Rangement — laissez cette fenêtre ouverte pendant que vous rangez."
echo ""
/usr/bin/python3 "$(dirname "$0")/app.py"
SH
chmod +x "$APP/Contents/Resources/Rangement.command"

cat > "$APP/Contents/MacOS/Rangement" <<'SH'
#!/bin/bash
RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
open -a Terminal "$RES/Rangement.command"
SH
chmod +x "$APP/Contents/MacOS/Rangement"
mkdir -p "$HOME/.rangement"

cat > "$APP/Contents/Info.plist" <<'PL'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Rangement</string>
  <key>CFBundleDisplayName</key><string>Rangement</string>
  <key>CFBundleIdentifier</key><string>fr.rangement.app</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>Rangement</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>LSUIElement</key><true/>
</dict></plist>
PL

# Icône : l'icône « dossier » de macOS.
ICON=/System/Library/CoreServices/CoreTypes.bundle/Contents/Resources/GenericFolderIcon.icns
[ -f "$ICON" ] && cp "$ICON" "$APP/Contents/Resources/AppIcon.icns"

# Retire le marquage « téléchargé d'Internet » pour que macOS ouvre l'app.
xattr -dr com.apple.quarantine "$APP" 2>/dev/null || true

echo "✅ Rangement est installé dans : $APP"
echo "   Vous le trouverez dans le Launchpad / Spotlight (tapez « Rangement »)."
echo "   Gardez « Accès complet au disque » activé pour Terminal : Rangement en a besoin."
open "$APP"
