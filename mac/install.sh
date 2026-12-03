#!/bin/bash
# One-time setup: puts a Tailor app in your Applications folder (and Launchpad, Spotlight).
# Double-clicking it updates Tailor, starts it and opens it in your browser. No Terminal needed after this.
set -e
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DEST="/Applications"
[ -w "$DEST" ] || DEST="$HOME/Applications"
APP="$DEST/Tailor.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$REPO/mac/Tailor.icns" "$APP/Contents/Resources/Tailor.icns"
cat >"$APP/Contents/MacOS/Tailor" <<LAUNCH
#!/bin/bash
exec "$REPO/mac/launch.sh"
LAUNCH
chmod +x "$APP/Contents/MacOS/Tailor" "$REPO/mac/launch.sh" "$REPO/run.sh"
cat >"$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Tailor</string>
  <key>CFBundleDisplayName</key><string>Tailor</string>
  <key>CFBundleIdentifier</key><string>local.tailor.launcher</string>
  <key>CFBundleExecutable</key><string>Tailor</string>
  <key>CFBundleIconFile</key><string>Tailor</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
</dict>
</plist>
PLIST
touch "$APP"
LSREG=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
[ -x "$LSREG" ] && "$LSREG" -f "$APP" >/dev/null 2>&1 || true
echo "Installed $APP"
echo "Open it from Launchpad or Spotlight, or drag it to the Dock."
open -R "$APP" 2>/dev/null || true
