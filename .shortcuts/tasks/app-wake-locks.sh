#!/data/data/com.termux/files/usr/bin/sh
# Apply the third-party wake-lock policy from the checked-out phone repo.
repo=${APP_WAKE_LOCKS_REPO:-$HOME}
exec python3 "$repo/tasker/app_wake_locks.py" "$@"
