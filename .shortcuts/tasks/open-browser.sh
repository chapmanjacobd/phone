#!/data/data/com.termux/files/usr/bin/bash
# Open one or more URLs in the default browser.

if [ "$#" -eq 0 ]; then
    echo "usage: open-browser.sh URL..." >&2
    exit 1
fi

log_dir=${XDG_STATE_HOME:-$HOME/.local/state}
mkdir -p "$log_dir"
for url in "$@"; do
    [ -n "$url" ] || continue
    case "$url" in
        *://*|*:*) ;;
        *) url="https://$url" ;;
    esac

    printf '%s\n' "$url" >> "$log_dir/url-log"
    am start --user 0 -a android.intent.action.VIEW -d "$url" >/dev/null
done
