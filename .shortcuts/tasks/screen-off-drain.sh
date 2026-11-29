#!/data/data/com.termux/files/usr/bin/sh
# Run the screen-off drain helper from the checked-out phone repo.
repo=${SCREEN_OFF_DRAIN_REPO:-$HOME}
exec python3 "$repo/tasker/screen_off_drain.py" "$@"
