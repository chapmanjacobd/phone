# Tasker

`tasker.xml` is a sanitized Tasker data backup. It keeps the profiles, tasks,
and project membership in git while replacing device identifiers such as
Bluetooth MAC addresses with stable tokens like `{{BT_MAC_1}}`.

The real values live in an untracked file next to the backup:

```sh
tasker/secrets.json
```

That file is created with mode `600` by the first `capture` or `sanitize`.
Never commit it.

## First migration

Export a data backup from Tasker (`Data > Backup`) or use the `Tasker Backup`
task that is part of this config, then:

```sh
python3 tasker/tasker.py capture
```

`capture` reads `/storage/emulated/0/tasker.xml` over `ssh phone`, replaces
secrets, writes `tasker/tasker.xml`, and updates `tasker/secrets.json`.

To sanitize a local copy instead:

```sh
python3 tasker/tasker.py sanitize backup.xml -o tasker/tasker.xml
```

## Everyday workflow

```sh
# See what changed on the phone since the last capture.
python3 tasker/tasker.py diff

# Verify that the tracked file contains no device secrets.
python3 tasker/tasker.py check

# Render the tracked config and import it into Tasker.
python3 tasker/tasker.py push

# Same, but over USB with adb instead of ssh.
python3 tasker/tasker.py --transport adb push
```

Tasker cannot import a full data backup from an exported activity. `push`
therefore renders a project export (`.prj.xml`) and imports that. The full
backup is still the source of truth and can be restored manually from Tasker's
`Data > Restore` screen (`push --full` uploads it).

## Command references

The tests check that every fish command and `.shortcuts` executable referenced
by `tasker.xml` exists in this repository. Run them after renaming helpers:

```sh
uv run --with pytest --with hypothesis pytest -q tasker/tests
```

## Full restore with rish

`push` imports a project, and Tasker refuses to replace a profile or task whose
name already exists. To update existing tasks, restore a full backup instead.
With Shizuku running, `restore.py` drives Tasker's `Data > Restore` screen
through `rish`:

```sh
python3 tasker/restore.py
python3 tasker/restore.py path/to/backup.xml
```

With no file argument it renders `tasker/tasker.xml` with `secrets.json` and
restores that. The backup is copied to
`/storage/emulated/0/tasker-restore.xml` before the file picker opens. Run this
on the phone; it needs `rish` in `PATH` and Shizuku running. It sets
`svc power stayon true` while restoring and restores the previous value
afterward; pass `--no-stay-awake` to skip that.

## Fast Appium restore

For host-side development loops, `restore_appium.py` drives the same restore
through Appium's UiAutomator2 driver over adb. It renders the tracked config on
the host, pushes it to the phone, starts its own Appium server, and selects UI
elements by text instead of coordinates.

```sh
npm install -g appium appium-uiautomator2-driver
appium driver install uiautomator2

uv run tasker/restore_appium.py
uv run tasker/restore_appium.py path/to/backup.xml
```

The first session installs the UiAutomator2 server APKs on the phone. Unlock
the phone and accept the install prompt; MIUI may block it with
`INSTALL_FAILED_USER_RESTRICTED`. After that, warm restores take a few seconds.
This path also sets `svc power stayon true` while it runs and restores the
previous value afterward; pass `--no-stay-awake` to skip that. Use
`--appium-url http://127.0.0.1:4723` to reuse a running server, and
`--udid` when more than one adb device is connected.

### Appium helper security

`io.appium.settings` is powerful: it requests SMS, background location,
Bluetooth, microphone, and settings permissions, and it exports receivers
without a permission guard. It also starts a foreground service and
notification listener while active. The script stops the helper processes and
disables the helper's notification listener and input methods after each run,
so a reboot will not restart it. When you are done with a development loop, use
`--cleanup uninstall` to remove all three Appium APKs; the next run reinstalls
them. `--cleanup none` leaves them running.

The UiAutomator2 server APKs are idle when no session is active. Wireless ADB
is the larger exposure: it grants full shell access, so turn it off when you are
not developing.

## Airplane mode automation

The tracked config contains:

- Profile `Night Charge Airplane` (23:00-06:00 while charging)
- Task `Night Charge Airplane On` (Airplane Mode on)
- Task `Night Charge Airplane Off` (Airplane Mode off)
- Manual `Intent Received` triggers for testing:
  - `com.chapmanjacobd.phone.AIRPLANE_ON`
  - `com.chapmanjacobd.phone.AIRPLANE_OFF`
  - `com.chapmanjacobd.phone.TASKER_BACKUP`

On current Android, Tasker's Airplane Mode action needs Shizuku, ADB Wi-Fi, or
root. `.github/setup-tasker.sh` starts Shizuku over USB when it is installed.
Granting `WRITE_SECURE_SETTINGS` is also done there for other settings actions.
If the phone reboots, make sure Shizuku is running again; otherwise the
airplane action fails and the profile leaves radios alone.

## Volume track gesture

Profile `Volume Track Gesture` listens for media-volume changes and skips
tracks when two changes happen within one second:

- Volume up, then volume down: next track
- Volume down, then volume up: previous track

It is adapted from the old `VolTrackNext` and `VolTrackPrev` profiles. The
tracker stores its last action in `%VolumeTrackAction` for inspection. Internal
state lives in `%VolumeTrackBusy`, `%VolumeTrackFirstDelta`, and
`%VolumeTrackLastVolume`.

The window is implemented with a one-second `Wait` in the first-change task;
the second change runs concurrently and compares the two deltas. No Shizuku or
root permission is needed because media control uses simulated media buttons.

## Setup integration

- `.github/setup.sh` is the Termux-side installer. It renders the tracked XML
  to `/storage/emulated/0/tasker-restore.xml` when local secrets exist so the
  phone's own `/storage/emulated/0/tasker.xml` backup is not overwritten.
- `.github/setup-tasker.sh` is the host-side helper. With USB debugging enabled
  it grants Tasker's restricted permissions, starts Shizuku, and imports the
  tracked project.

## Adding a new kind of secret

Add a pattern to `SECRET_PATTERNS` in `tasker/tasker.py`, add tests, and run:

```sh
uv run --with pytest --with hypothesis pytest -q tasker/tests
```
