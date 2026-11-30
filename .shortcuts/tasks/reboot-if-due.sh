#!/data/data/com.termux/files/usr/bin/sh
# Reboot on the every-3-days schedule from the checked-out phone repo.
repo=${REBOOT_IF_DUE_REPO:-$HOME}
exec python3 "$repo/tasker/reboot_if_due.py" "$@"
