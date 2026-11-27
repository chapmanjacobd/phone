#!/bin/bash

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
cd "$repo_root" || exit 1

: "${PREFIX:=/data/data/com.termux/files/usr}"
export PREFIX
export SVDIR="${SVDIR:-$PREFIX/var/service}"
export LOGDIR="${LOGDIR:-$PREFIX/var/log}"

# Copy tracked copies of $PREFIX files back into $PREFIX. With no arguments,
# restores the whole .termux/prefix tree; otherwise only the named subtrees.
restore_prefix() (
    set -e
    src="$repo_root/.termux/prefix"
    [ -d "$src" ] || exit 0
    roots=("$@")
    [ ${#roots[@]} -gt 0 ] || roots=(.)
    for root in "${roots[@]}"; do
        [ -e "$src/$root" ] || [ -L "$src/$root" ] || continue
        while IFS= read -r -d '' rel; do
            rel=${rel#./}
            dest="$PREFIX/$rel"
            mkdir -p "$(dirname "$dest")"
            cp -a "$src/$rel" "$dest"
        done < <(cd "$src" && find "$root" \( -type f -o -type l \) -print0)
    done
)

# APT sources and pip config must be restored before installing packages.
restore_prefix etc || exit 1
apt update

termux-setup-storage

apt install $(cat "$repo_root/.github/apt_installed")
pip install --upgrade requests pip wheel
pip install $(cat "$repo_root/.github/pip_installed")
for dep in $(cat "$repo_root/.github/go_installed"); do
    go install "$dep"
done

# Restore overrides after package installation: packages write their default
# service scripts and config files during install.
restore_prefix || exit 1

# cronie owns var/service/crond/run. Divert its copy so package upgrades write
# to run.distrib instead of overwriting the hardened run script above.
crond_run="$PREFIX/var/service/crond/run"
if [ -e "$crond_run" ] && ! dpkg-divert --list "$crond_run" | grep -q .; then
    dpkg-divert --package cronie \
        --divert "$crond_run.distrib" --add "$crond_run" >/dev/null
fi

# Git checkouts do not preserve 700 modes, but service run scripts should not
# be world-readable.
[ -f "$SVDIR/crond/run" ] && chmod 700 "$SVDIR/crond/run"
[ -f "$SVDIR/crond/finish" ] && chmod 700 "$SVDIR/crond/finish"
[ -f "$SVDIR/sshd/run" ] && chmod 700 "$SVDIR/sshd/run"

for f in ./.shortcuts/tasks/*.sh
do
  termux-fix-shebang "$f"
done

# Install the tracked crontab. The spool filename is the Termux username, so
# use crontab(1) instead of tracking var/spool/cron directly.
if command -v crontab >/dev/null 2>&1 && [ -f "$repo_root/.jobs/crontab" ]; then
    crontab "$repo_root/.jobs/crontab"
fi

if [ -x "$PREFIX/bin/service-daemon" ]; then
    "$PREFIX/bin/service-daemon" start >/dev/null 2>&1 || true
fi

enable_service() {
    name=$1
    [ -d "$SVDIR/$name" ] || return 0
    rm -f "$SVDIR/$name/down"
    sv up "$name" >/dev/null 2>&1 || true
}

disable_service() {
    name=$1
    [ -d "$SVDIR/$name" ] || return 0
    touch "$SVDIR/$name/down"
    sv down "$name" >/dev/null 2>&1 || true
}

enable_service sshd
enable_service crond
# Apply the hardened crond run script now instead of at the next boot.
sv restart crond >/dev/null 2>&1 || true

disable_service postgres
disable_service postgres/log
disable_service ssh-agent
disable_service tx11
disable_service tx11-xfce4

termux-open --view --content-type "application/vnd.android.package-archive" bin/moddh-1.01-release.apk

wget -nc https://github.com/termux/termux-tasker/releases/download/v0.6.0/termux-tasker_v0.6.0+github-debug.apk
wget -nc https://github.com/termux/termux-api/releases/download/v0.50.1/termux-api_v0.50.1+github-debug.apk
wget -nc https://github.com/termux/termux-widget/releases/download/v0.13.0/termux-widget_v0.13.0+github-debug.apk
wget -nc https://github.com/termux/termux-boot/releases/download/v0.8.1/termux-boot-app_v0.8.1+github.debug.apk
wget -nc https://f-droid.org/F-Droid.apk

ln -sf $PREFIX/bin/termux-clipboard-set $PREFIX/bin/xclip

rm -f storage/external-1

key.refresh.ssh phone

adb shell pm grant net.dinglisch.android.taskerm android.permission.SET_MEDIA_KEY_LISTENER
