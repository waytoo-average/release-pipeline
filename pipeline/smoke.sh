#!/usr/bin/env bash
# Installs the finished Android bundle on the emulator the way Google Play would, starts it twice and looks for a crash.
#   smoke.sh <file.aab> <package>
set -euo pipefail
app=$2
mkdir -p smoke
curl -fsSL -o bundletool.jar https://github.com/google/bundletool/releases/download/1.18.2/bundletool-all-1.18.2.jar
# bundletool signs with the usual debug key; a fresh machine has none.
[ -f ~/.android/debug.keystore ] || keytool -genkeypair -keystore ~/.android/debug.keystore -alias androiddebugkey \
  -storepass android -keypass android -keyalg RSA -validity 30 -dname CN=debug 2> /dev/null
java -jar bundletool.jar build-apks --bundle="$1" --output=app.apks --connected-device
java -jar bundletool.jar install-apks --apks=app.apks
adb logcat -c
for start in first second; do
  adb shell am force-stop $app
  adb shell monkey -p $app -c android.intent.category.LAUNCHER 1 > /dev/null
  sleep 25
  adb exec-out screencap -p > "smoke/$start.png"
  if ! adb shell pidof $app > /dev/null; then
    adb logcat -d -t 400 '*:E' > smoke/log.txt; tail -60 smoke/log.txt
    echo "::error::the app is not running 25 seconds after its $start start"; exit 1
  fi
done
adb logcat -d > smoke/log.txt
if grep -E "FATAL EXCEPTION|Fatal signal|ANR in $app" smoke/log.txt; then echo "::error::the app crashed"; exit 1; fi
# Home, so that the session is closed and sent.
adb shell input keyevent KEYCODE_HOME; sleep 10
echo "Started twice without a crash"
