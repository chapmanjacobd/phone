# phone

Phoneware

Install the latest [termux](https://github.com/termux/termux-app/releases).

```sh
pkg update
pkg upgrade
pkg install git
rm -rf .termux/
cd ..
git clone https://github.com/chapmanjacobd/phone home/
cd home/
bash .github/setup.sh
```

`setup.sh` installs the packages in `.github/apt_installed` and
`.github/pip_installed`, restores tracked `$PREFIX` files from
`.termux/prefix`, installs `.jobs/crontab`, and enables `sshd` and `crond`.

## stderr coloring

Interactive fish sessions set `LD_PRELOAD` to
[stderred](https://github.com/ku1ik/stderred), which colors stderr red so it
stands out from stdout. The library is tracked prebuilt at
`.local/lib64/libstderred.so`, outside `$PREFIX` so package upgrades cannot
overwrite it.

The tracked library is for Android arm64. If you switch to a device with a
different CPU ABI, rebuild and commit it on the phone:

```sh
pkg install clang cmake git
d=$(mktemp -d)
git clone --depth 1 https://github.com/ku1ik/stderred "$d/stderred"
cmake -S "$d/stderred/src" -B "$d/build" -DCMAKE_BUILD_TYPE=MinSizeRel
cmake --build "$d/build" --target stderred
llvm-strip --strip-unneeded "$d/build/libstderred.so"
cp "$d/build/libstderred.so" ~/.local/lib64/
```

The current copy was built from stderred commit
`cf0d118440a930024b4a58a9d787debc492256b7`.

## Tasker

Tasker profiles and tasks are tracked in
[`tasker/tasker.xml`](../tasker/tasker.xml) with device secrets replaced by
tokens. See [tasker/README.md](../tasker/README.md) for the capture, restore,
and import workflow. After you enable USB debugging on the phone, run this from
the host to grant Tasker's restricted permissions, start Shizuku, and import
the tracked project:

```sh
bash .github/setup-tasker.sh
```
