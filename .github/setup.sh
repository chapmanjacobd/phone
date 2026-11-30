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
for dep in $(cat "$repo_root/.github/cargo_installed"); do
    cargo install "$dep"
done

# Restore overrides after package installation: packages write their default
# service scripts and config files during install.
restore_prefix || exit 1

# stderred colors stderr red in interactive fish sessions. Its prebuilt
# Android arm64 library is tracked at .local/lib64/libstderred.so, outside
# $PREFIX so package upgrades cannot overwrite it. It was built from commit
# cf0d118440a930024b4a58a9d787debc492256b7 of
# https://github.com/ku1ik/stderred.
#
# On a device with a different CPU ABI, rebuild and commit the library:
#   pkg install clang cmake git
#   d=$(mktemp -d)
#   git clone --depth 1 https://github.com/ku1ik/stderred "$d/stderred"
#   cmake -S "$d/stderred/src" -B "$d/build" -DCMAKE_BUILD_TYPE=MinSizeRel
#   cmake --build "$d/build" --target stderred
#   llvm-strip --strip-unneeded "$d/build/libstderred.so"
#   cp "$d/build/libstderred.so" "$repo_root/.local/lib64/"

# cronie owns var/service/crond/run. Divert its copy so package upgrades write
# to run.distrib instead of overwriting the hardened run script above.
crond_run="$PREFIX/var/service/crond/run"
if [ -e "$crond_run" ] && ! dpkg-divert --list "$crond_run" | grep -q .; then
    dpkg-divert --package cronie \
        --divert "$crond_run.distrib" --add "$crond_run" >/dev/null
fi

# openssh owns var/service/sshd/run and recreates sshd/down on upgrade. Divert
# both so the weekly pkg upgrade cannot disable the tailnet-only sshd service.
for name in run down; do
    path="$SVDIR/sshd/$name"
    if ! dpkg-divert --list "$path" | grep -q .; then
        dpkg-divert --package openssh \
            --divert "$path.distrib" --add "$path" >/dev/null 2>&1 || true
    fi
done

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

if [ -f bin/moddh-1.01-release.apk ]; then
    termux-open --view --content-type "application/vnd.android.package-archive" bin/moddh-1.01-release.apk
fi

wget -nc https://github.com/termux/termux-tasker/releases/download/v0.6.0/termux-tasker_v0.6.0+github-debug.apk
wget -nc https://github.com/termux/termux-api/releases/download/v0.50.1/termux-api_v0.50.1+github-debug.apk
wget -nc https://github.com/termux/termux-widget/releases/download/v0.13.0/termux-widget_v0.13.0+github-debug.apk
wget -nc https://github.com/termux/termux-boot/releases/download/v0.8.1/termux-boot-app_v0.8.1+github.debug.apk
wget -nc https://f-droid.org/F-Droid.apk

ln -sf $PREFIX/bin/termux-clipboard-set $PREFIX/bin/xclip

# The tracked alias points at ~/.ssh/ranch. Copy the old shared-storage key
# there once, if it is still around.
if [ -f storage/shared/Android/SECURE/ranch ]; then
    install -m 600 storage/shared/Android/SECURE/ranch "$HOME/.ssh/ranch"
fi

if ! fish -c 'key.refresh.ssh phone'; then
    echo "could not provision the phone SSH key; check that pakon is reachable" >&2
    exit 1
fi

command -v termux-reload-settings >/dev/null 2>&1 && termux-reload-settings || true

# Tasker configuration is tracked in tasker/tasker.xml with device secrets
# replaced by tokens. Render it here when the untracked secrets file exists.
if command -v python3 >/dev/null 2>&1 && [ -f "$repo_root/tasker/tasker.xml" ]; then
    if python3 "$repo_root/tasker/tasker.py" \
        --tracked "$repo_root/tasker/tasker.xml" \
        render "$repo_root/tasker/tasker.xml" -o /storage/emulated/0/tasker-restore.xml; then
        echo "Tasker: rendered tracked config to /storage/emulated/0/tasker-restore.xml"
    else
        echo "Tasker: could not render the tracked config; restore a raw backup with restore.py or copy secrets.json from private storage" >&2
    fi
fi

# Tasker's import/restore intents are app-only, so the final import is done
# from the host over USB debugging. Run this script on the host after setup.
if command -v adb >/dev/null 2>&1 && adb get-state >/dev/null 2>&1; then
    bash "$repo_root/.github/setup-tasker.sh" || true
else
    echo "Tasker: run .github/setup-tasker.sh from the host with USB debugging to import tasker/tasker.xml"
fi
