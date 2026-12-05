#!/bin/bash
set -euo pipefail
BASE="$(cd "$(dirname "$0")" && pwd)"
APP_NAME="CLI Manager"
BUILD="$BASE/build"
APP="$BUILD/$APP_NAME.app"

rm -rf "$BUILD"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

echo "==> building icon"
xcrun swiftc -O -swift-version 5 -o "$BUILD/makeicon" "$BASE/native/makeicon.swift"
"$BUILD/makeicon" "$BUILD/AppIcon.iconset"
iconutil -c icns "$BUILD/AppIcon.iconset" -o "$APP/Contents/Resources/AppIcon.icns"

echo "==> compiling app"
if [[ "${1:-}" == "--universal" ]]; then
  echo "    (universal x86_64 + arm64 release build)"
  for ARCH in x86_64 arm64; do
    xcrun swiftc -O -swift-version 5 -parse-as-library \
      -target "$ARCH-apple-macosx14.0" \
      -o "$BUILD/CLI Manager-$ARCH" "$BASE/native/CLI Manager.swift"
  done
  lipo -create "$BUILD/CLI Manager-x86_64" "$BUILD/CLI Manager-arm64" \
    -output "$APP/Contents/MacOS/$APP_NAME"
  rm -f "$BUILD/CLI Manager-x86_64" "$BUILD/CLI Manager-arm64"
elif [[ -z "${1:-}" ]]; then
  HOST_ARCH="$(uname -m)"
  if [[ "$HOST_ARCH" == "x86_64" ]] && [[ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" == "1" ]]; then
    HOST_ARCH="arm64"
  fi
  echo "    (native $HOST_ARCH build; pass --universal for fat binary)"
  xcrun swiftc -O -swift-version 5 -parse-as-library \
    -target "$HOST_ARCH-apple-macosx14.0" \
    -o "$APP/Contents/MacOS/$APP_NAME" "$BASE/native/CLI Manager.swift"
else
  echo "Unknown argument: $1 (supported: --universal)" >&2
  exit 1
fi

echo "==> copying backend"
mkdir -p "$APP/Contents/Resources/backend"
cp "$BASE"/cli_manager.py "$BASE"/server.py "$BASE"/scanner.py \
   "$BASE"/pkgmgr.py "$BASE"/jobs.py "$BASE"/netproxy.py "$BASE"/descriptions.py \
   "$APP/Contents/Resources/backend/"
cp -R "$BASE/web" "$APP/Contents/Resources/backend/web"

echo "==> writing Info.plist"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>CLI Manager</string>
  <key>CFBundleDisplayName</key>
  <string>CLI Manager</string>
  <key>CFBundleIdentifier</key>
  <string>com.local.climanager</string>
  <key>CFBundleExecutable</key>
  <string>CLI Manager</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIconName</key>
  <string>AppIcon</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>1.0</string>
  <key>CFBundleVersion</key>
  <string>1</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>LSMinimumSystemVersion</key>
  <string>14.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSHumanReadableCopyright</key>
  <string>本机 CLI 工具管理面板</string>
  <key>LSApplicationCategoryType</key>
  <string>public.app-category.developer-tools</string>
</dict>
</plist>
PLIST

echo "==> signing"
codesign --force --deep --sign - "$APP" 2>&1 | tail -2

echo "==> installing to /Applications"
# a running instance keeps its own backend alive — stop it first, otherwise
# the old copy lingers from a deleted bundle
osascript -e "quit app \"$APP_NAME\"" 2>/dev/null || true
pkill -f "/Applications/$APP_NAME.app/Contents/MacOS/$APP_NAME" 2>/dev/null || true
sleep 2
rm -rf "/Applications/$APP_NAME.app"
cp -R "$APP" "/Applications/$APP_NAME.app"
codesign --force --deep --sign - "/Applications/$APP_NAME.app" 2>&1 | tail -2
touch "/Applications/$APP_NAME.app"

echo "==> done"
ls -la "/Applications/$APP_NAME.app/Contents/MacOS/"
du -sh "/Applications/$APP_NAME.app"
