#!/data/data/com.termux/files/usr/bin/sh
# Run the screen wake guard from the checked-out phone repo.
repo=${WAKE_GUARD_REPO:-$HOME}
exec python3 "$repo/tasker/screen_wake_guard.py" "$@"
