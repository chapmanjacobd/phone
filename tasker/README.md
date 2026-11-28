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
on the phone; it needs `rish` in `PATH` and Shizuku running.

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
