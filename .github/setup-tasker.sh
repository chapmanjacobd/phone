#!/bin/bash
# Host-side Tasker setup. Run this from the repo with the phone connected over
# USB and USB debugging enabled.

set -euo pipefail

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
cd "$repo_root" || exit 1

tasker_package=net.dinglisch.android.taskerm

if ! command -v adb >/dev/null 2>&1; then
    echo "adb is required; install android-tools and enable USB debugging" >&2
    exit 1
fi

# adb refuses every command when both the USB and wireless debugging transports
# are listed. Prefer the USB device unless the caller picks one explicitly.
adb_serial=${ADB_SERIAL:-}
if [[ -z "$adb_serial" ]]; then
    adb_serial=$(adb devices | awk 'NR > 1 && $2 == "device" && $1 !~ /_adb-tls-connect/ {print $1; exit}')
    if [[ -z "$adb_serial" ]]; then
        adb_serial=$(adb devices | awk 'NR > 1 && $2 == "device" {print $1; exit}')
    fi
fi
if [[ -z "$adb_serial" ]]; then
    echo "no adb device; connect the phone and enable USB debugging" >&2
    exit 1
fi
adb() { command adb -s "$adb_serial" "$@"; }

adb wait-for-device

if ! adb shell pm list packages "$tasker_package" | grep -q "package:$tasker_package"; then
    echo "Tasker is not installed on the connected device" >&2
    echo "Install it with Obtainium (the export is in .github/) and rerun" >&2
    exit 1
fi

# These permissions are not grantable from the UI. Tasker uses them for media
# buttons and for settings that are otherwise blocked on modern Android.
adb shell pm grant "$tasker_package" android.permission.SET_MEDIA_KEY_LISTENER 2>/dev/null || true
adb shell pm grant "$tasker_package" android.permission.WRITE_SECURE_SETTINGS 2>/dev/null || true

# The screen-wake guard reads PowerManagerService from the system log buffer as
# Termux. READ_LOGS is grantable over adb and makes the local shell sufficient;
# if it is missing the helper falls back to Shizuku/rish.
adb shell pm grant com.termux android.permission.READ_LOGS 2>/dev/null || true

# Device Administrator is intentionally not used: it changed the lock screen and
# broke fingerprint unlock on this phone. The guard sleeps the screen with
# Tasker's Turn Off action instead.

# The package-delivery profile listens for Gmail notifications. Tasker's
# Notification event needs its listener service enabled in Android settings.
adb shell cmd notification allow_listener \
    net.dinglisch.android.taskerm/net.dinglisch.android.taskerm.NotificationListenerService \
    2>/dev/null || true

# Install the package-delivery alert sound and make MediaStore index it so
# Tasker's Play Ringtone action can find it by title.
alert_sound_remote=/storage/emulated/0/Notifications/truck-reversing-beep.ogg
adb push "$repo_root/tasker/sounds/truck-reversing-beep.ogg" "$alert_sound_remote" >/dev/null
adb shell am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE \
    -d "file://$alert_sound_remote" >/dev/null

# The screen-off drain helper runs from Termux and needs Shizuku, and both it
# and Tasker are stopped from running when Android puts them in Doze. Termux
# addons share the Termux UID, so one entry covers Termux, Termux:API, and
# Termux:Tasker.
for package in com.termux "$tasker_package"; do
    adb shell dumpsys deviceidle whitelist +"$package" >/dev/null 2>&1 || true
done

# Shizuku is used by the Termux helpers for screen-off drain and the wake
# guard's system log read. Tasker's Airplane Mode action can use
# WRITE_SECURE_SETTINGS, but Tasker also treats Shizuku as a fallback.
if adb shell pm list packages moe.shizuku.privileged.api | grep -q .; then
    # Keep Shizuku reachable from Termux. Without the whitelist entry rish can
    # wait for a timeout before reporting that the connection was blocked.
    adb shell dumpsys deviceidle whitelist +moe.shizuku.privileged.api \
        >/dev/null 2>&1 || true
    # Shizuku 13.6 starts itself on a trusted WLAN after a reboot, but only
    # when it may toggle wireless debugging and stay in the background.
    adb shell pm grant moe.shizuku.privileged.api \
        android.permission.WRITE_SECURE_SETTINGS 2>/dev/null || true
    adb shell cmd appops set moe.shizuku.privileged.api RUN_IN_BACKGROUND allow \
        >/dev/null 2>&1 || true
    adb shell cmd appops set moe.shizuku.privileged.api RUN_ANY_IN_BACKGROUND allow \
        >/dev/null 2>&1 || true

    if adb shell ps -A | grep -q shizuku_server; then
        echo "Shizuku is already running"
    else
        # Shizuku 13.6 removed start.sh. The starter is libshizuku.so inside
        # the installed APK; copy it to a stable path so later runs do not
        # depend on the app's random install directory.
        shizuku_starter=/data/local/tmp/shizuku
        if ! adb shell test -x "$shizuku_starter"; then
            abi=$(adb shell getprop ro.product.cpu.abi | tr -d '\r')
            case "$abi" in
                arm64-v8a) lib_dir=arm64 ;;
                armeabi-v7a) lib_dir=arm ;;
                *) lib_dir=$abi ;;
            esac
            adb shell "p=\$(pm path moe.shizuku.privileged.api | head -n1 | cut -d: -f2); cp \"\$(dirname \"\$p\")/lib/$lib_dir/libshizuku.so\" $shizuku_starter; chmod 755 $shizuku_starter" \
                >/dev/null 2>&1 || true
        fi
        if adb shell test -x "$shizuku_starter"; then
            adb shell "$shizuku_starter" >/dev/null 2>&1 ||
                echo "Shizuku did not start; the drain helper may fail" >&2
        else
            echo "Shizuku is installed but not running; open the app and run the start command it shows" >&2
        fi
        echo "For automatic restart after a reboot, enable Start on boot in Shizuku and pair wireless debugging on a trusted Wi-Fi network (Shizuku 13.6+, Android 13+)." >&2
    fi
fi

# On a fresh install, import the whole tracked project. On an already
# configured phone, only import profiles and tasks that are missing: Tasker
# refuses to import a name that already exists.
if adb shell test -f /storage/emulated/0/tasker.xml; then
    python3 tasker/tasker.py --transport adb add-new
else
    python3 tasker/tasker.py --transport adb push
fi
