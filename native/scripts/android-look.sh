#!/bin/bash
# used by .github/workflows/android.yml: opens both builds on the emulator and keeps pictures in out/
ID=au.wisebyte.wisebyte; export PATH="$PATH:$HOME/.maestro/bin"
mkdir -p out
alive() { adb shell pidof $ID > /dev/null && echo "RUNNING $1" | tee -a out/result.txt || echo "NOT RUNNING $1" | tee -a out/result.txt; }
adb install -r /tmp/apk/plain.apk
adb logcat -c
adb shell monkey -p $ID -c android.intent.category.LAUNCHER 1; sleep 20
adb exec-out screencap -p > out/01-paywall.png; alive "paywall build"
adb uninstall $ID
adb install -r /tmp/apk/tester.apk
maestro test native/scripts/android-flow.yaml 2>&1 | tee -a out/result.txt
alive "after the walk-through"
find ~/.maestro/tests . -name "[01][0-9]-*.png" -not -path "./out/*" -not -path "*/node_modules/*" -exec cp -n {} out/ \; 2>/dev/null
adb shell input keyevent HOME; sleep 2; adb shell input swipe 540 1800 540 400; sleep 3
adb exec-out screencap -p > out/14-launcher.png
adb logcat -d -s AndroidRuntime:E ReactNativeJS:V | tail -60 > out/log.txt
exit 0
