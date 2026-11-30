#!/data/data/com.termux/files/usr/bin/sh
# Open Google Home on the Automations page through Shizuku.
set -eu

rish=${RISH:-}
if [ -z "$rish" ]; then
    rish=$(command -v rish || true)
fi
if [ -z "$rish" ]; then
    rish=$HOME/bin/rish
fi
if [ ! -x "$rish" ]; then
    echo "rish is not executable: $rish" >&2
    exit 1
fi

# Restarting the app avoids leaving an already-open routine settings webview
# in front of the automation list.
"$rish" -c 'am force-stop com.google.android.apps.chromecast.app'
"$rish" -c 'am start -a android.intent.action.VIEW -d googlehome://automations'
