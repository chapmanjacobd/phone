#!/data/data/com.termux/files/usr/bin/sh
# Check Tailscale and the tailnet-only sshd from the checked-out phone repo.
repo=${TAILNET_WATCHDOG_REPO:-$HOME}
python3 "$repo/tasker/tailnet_watchdog.py" "$@"
status=$?

# Re-apply the third-party wake-lock policy once a day from this existing
# five-minute schedule. The helper is idempotent; normal ticks only report
# that no pass is due.
if [ "$1" = check ] && [ "${2:-}" != "--dry-run" ]; then
    python3 "$repo/tasker/app_wake_locks.py" apply-if-due --hour 23
fi

exit $status
