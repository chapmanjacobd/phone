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
    if adb shell ps -A | grep -q shizuku_server; then
        echo "Shizuku is already running"
    else
        shizuku_start=/storage/emulated/0/Android/data/moe.shizuku.privileged.api/start.sh
        if adb shell test -f "$shizuku_start"; then
            adb shell sh "$shizuku_start" ||
                echo "Shizuku did not start; the drain and wake helpers may fail" >&2
        else
            echo "Shizuku is installed but not running; start it from the Shizuku app" >&2
        fi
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
