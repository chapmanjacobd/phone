#!/bin/bash
# Host-side Tasker setup. Run this from the repo with the phone connected over
# USB and USB debugging enabled.

set -euo pipefail

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
cd "$repo_root" || exit 1

tasker_package=net.dinglisch.android.taskerm
tasker_settings_package=com.joaomgcd.taskersettings
tasker_settings_url=https://github.com/joaomgcd/TaskerSettings/releases/download/2.0.0/Tasker.Settings.2.0.0.apk

if ! command -v adb >/dev/null 2>&1; then
    echo "adb is required; install android-tools and enable USB debugging" >&2
    exit 1
fi

# adb refuses every command when both the USB and wireless debugging transports
# are listed. Prefer the USB device unless the caller picks one explicitly.
# Accept the older ADB_SERIAL spelling as well, but pass ANDROID_SERIAL to
# tasker.py so the shell and Python choose the same device.
adb_serial=${ANDROID_SERIAL:-${ADB_SERIAL:-}}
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
export ANDROID_SERIAL=$adb_serial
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
# Termux:Tasker needs this grant to run commands and return %stdout/%stderr.
adb shell pm grant "$tasker_package" com.termux.permission.RUN_COMMAND 2>/dev/null || true

# Android 14+ and current Tasker versions delegate Custom Setting to the
# Tasker Settings helper app. Without it those actions fail with
# "Can't run Custom Setting with Tasker Settings".
if ! adb shell pm list packages "$tasker_settings_package" | grep -q "package:$tasker_settings_package"; then
    tasker_settings_apk=${TASKER_SETTINGS_APK:-}
    tasker_settings_tmp=
    if [[ -z $tasker_settings_apk ]]; then
        tasker_settings_tmp=$(mktemp "${TMPDIR:-/tmp}/Tasker.Settings.XXXXXX.apk")
        tasker_settings_apk=$tasker_settings_tmp
        if command -v curl >/dev/null 2>&1; then
            curl -fsSL "$tasker_settings_url" -o "$tasker_settings_apk" || tasker_settings_apk=
        elif command -v wget >/dev/null 2>&1; then
            wget -qO "$tasker_settings_apk" "$tasker_settings_url" || tasker_settings_apk=
        else
            tasker_settings_apk=
        fi
    fi
    if [[ -n $tasker_settings_apk ]]; then
        adb install -r --bypass-low-target-sdk-block "$tasker_settings_apk" >/dev/null ||
            echo "could not install Tasker Settings; Custom Setting actions will fail" >&2
    else
        echo "Tasker Settings is not installed and could not be downloaded" >&2
        echo "Set TASKER_SETTINGS_APK or install it from https://github.com/joaomgcd/TaskerSettings/releases" >&2
    fi
    if [[ -n $tasker_settings_tmp ]]; then
        rm -f "$tasker_settings_tmp"
    fi
fi
if adb shell pm list packages "$tasker_settings_package" | grep -q "package:$tasker_settings_package"; then
    adb shell pm grant "$tasker_settings_package" android.permission.WRITE_SECURE_SETTINGS 2>/dev/null || true
    adb shell pm grant "$tasker_settings_package" android.permission.WRITE_SETTINGS 2>/dev/null || true
    adb shell dumpsys deviceidle whitelist +"$tasker_settings_package" >/dev/null 2>&1 || true
fi

# The notification archive uses Tasker's Notification event, which needs its
# listener service enabled in Android settings.
adb shell cmd notification allow_listener \
    net.dinglisch.android.taskerm/net.dinglisch.android.taskerm.NotificationListenerService \
    2>/dev/null || true

# HyperOS lights the screen for interruptive (heads-up) notifications even when
# the lock-screen notification wake setting is off. Disable heads-up globally
# so an app notification cannot wake the screen; notifications still arrive in
# the shade with their sound and vibration. The vendor powerkeeper switch is
# the other half of the same policy on MIUI. See tasker/README.md#notification-screen-wake.
adb shell settings put global heads_up_notifications_enabled 0
adb shell settings put system power_center_wakeup_notification 0

# Android's cached-app freezer can freeze Termux:API, so API commands hang
# until the app is unfrozen. Disable it globally; this is a system-wide switch,
# not a per-app exemption. See termux/termux-api#638 and
# tasker/README.md#cached-app-freezer.
adb shell settings put global cached_apps_freezer disabled

# The settings above cannot stop an app that takes its own full wake lock with
# ACQUIRE_CAUSES_WAKEUP. Meetup and Too Good To Go use the Braze push SDK for
# marketing notifications, and HyperOS honours the wake lock even though the
# app lacks TURN_SCREEN_ON. Ignore the apps' wake locks now, before the daily
# app_wake_locks.py pass covers every third-party package. See
# tasker/README.md#app-wake-locks.
for package in com.meetup com.app.tgtg; do
    adb shell cmd appops set "$package" WAKE_LOCK ignore
done

# The screen-off drain helper runs from Termux and needs Shizuku, and both it
# and Tasker are stopped from running when Android puts them in Doze. Termux
# addons share the Termux UID, so one entry covers Termux, Termux:API, and
# Termux:Tasker.
for package in com.termux "$tasker_package"; do
    adb shell dumpsys deviceidle whitelist +"$package" >/dev/null 2>&1 || true
done

# Shizuku is used by the Termux helpers for screen-off drain. Tasker's Airplane
# Mode action can use WRITE_SECURE_SETTINGS, but Tasker also treats Shizuku as
# a fallback.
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
        # depend on the app's random install directory. Refresh the copy after
        # an app update, since the starter changes with the app.
        shizuku_starter=/data/local/tmp/shizuku
        abi=$(adb shell getprop ro.product.cpu.abi | tr -d '\r')
        case "$abi" in
            arm64-v8a) lib_dir=arm64 ;;
            armeabi-v7a) lib_dir=arm ;;
            *) lib_dir=$abi ;;
        esac
        adb shell "p=\$(pm path moe.shizuku.privileged.api | head -n1 | cut -d: -f2); cp \"\$(dirname \"\$p\")/lib/$lib_dir/libshizuku.so\" $shizuku_starter; chmod 755 $shizuku_starter" \
            >/dev/null 2>&1 || true
        if adb shell test -x "$shizuku_starter"; then
            adb shell "$shizuku_starter" >/dev/null 2>&1 ||
                echo "Shizuku did not start; the drain helper may fail" >&2
        else
            echo "Shizuku is installed but not running; open the app and run the start command it shows" >&2
        fi
        echo "For automatic restart after a reboot, enable Start on boot in Shizuku and pair wireless debugging on a trusted Wi-Fi network (Shizuku 13.6+, Android 13+)." >&2
    fi
fi

# The restore trigger is part of the tracked config, so a fresh Tasker install
# cannot receive `apply` until the project has been imported once. Check for
# the trigger's registered broadcast receiver: when it is present, `apply`
# replaces the whole configuration. Otherwise import the project, which also
# works over adb because it only uses shared storage.
if python3 tasker/tasker.py --transport adb --adb-serial "$adb_serial" has-restore-trigger; then
    if ssh -o BatchMode=yes -o ConnectTimeout=2 phone true 2>/dev/null; then
        python3 tasker/tasker.py --transport ssh --adb-serial "$adb_serial" apply
    else
        echo "Tasker has the restore trigger but ssh to phone is unavailable; apply needs SSH" >&2
        exit 1
    fi
else
    python3 tasker/tasker.py --transport adb --adb-serial "$adb_serial" push
fi
