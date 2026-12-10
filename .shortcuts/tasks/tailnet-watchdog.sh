#!/data/data/com.termux/files/usr/bin/sh
# Check Tailscale and the tailnet-only sshd from the checked-out phone repo.
repo=${TAILNET_WATCHDOG_REPO:-$HOME}
python3 "$repo/tasker/tailnet_watchdog.py" "$@"
status=$?
exit $status
