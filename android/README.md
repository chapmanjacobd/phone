# Android configuration

This directory tracks the Android-side settings that Google Backup does not
restore reliably: the installed-app inventory, default app roles, selected
settings, and the quick-settings layout. It is a companion to the Termux
dotfiles and the Tasker config, not a replacement for app-native backups.

The snapshot deliberately leaves out device identifiers, runtime permission
state, Wi-Fi passwords, account names, and personal content. `allowlist.py` is
the complete list of settings that are captured and replayed.

## Capture

On the phone, with Shizuku running:

```sh
python3 android/snapshot.py
```

From another machine that can reach the phone over SSH:

```sh
python3 android/snapshot.py --ssh phone
```

Add `--check` to compare the device with the tracked files without writing
them. It exits 1 when something changed, which is useful from cron or a
pre-restore check.

The command writes `android/tracked/`:

| File | Contents |
| --- | --- |
| `apps-system.txt` | Installed system packages that are not disabled, one per line |
| `apps-<installer>.txt` | Non-system packages that are not disabled, grouped by installer |
| `apps-disabled.txt` | Packages disabled on the phone (`pm list packages -d`) |
| `apps-system-uninstalled.txt` | System packages uninstalled for the user (the debloat list) |
| `roles.tsv` | Default apps for each user and role |
| `settings-system.tsv`, `settings-secure.tsv`, `settings-global.tsv` | Allowlisted settings only |
| `quick-settings-tiles.txt` | Quick-settings tiles in order |

Installer files are named after the installer package, for example
`apps-com.android.vending.txt`, `apps-org.fdroid.fdroid.txt`, and
`apps-dev.imranr.obtainium.fdroid.txt`. Packages with no installer go to
`apps-unknown.txt`. Every `apps-*.txt` file is a plain package list with no
header, so it can be fed directly to `pm`.

The app lists are disjoint: a disabled package appears only in
`apps-disabled.txt`, not in `apps-system.txt` or an installer list. This makes
`cat android/tracked/apps-*.txt` a complete inventory with no duplicates.

`apps-disabled.txt` comes from `pm list packages -d`. `apps-system-uninstalled.txt`
is the difference between all system packages and installed system packages.
They are kept separate because restoring them uses different commands.

## Restore

The default is a dry run that prints copy-pasteable commands:

```sh
python3 android/restore.py
```

Apply after the apps are installed:

```sh
python3 android/restore.py --apply
```

Limit the categories with `--only`:

```sh
python3 android/restore.py --only settings,roles,tiles --apply
```

Categories: `settings`, `roles`, `tiles`.

`--only packages` is opt-in and deliberately not part of the default `all`
because it changes which apps are available. It runs `pm disable-user --user 0`
for `apps-disabled.txt` and `pm uninstall -k --user 0` for
`apps-system-uninstalled.txt`.

Remote apply works the same way:

```sh
python3 android/restore.py --ssh phone --apply
```

Settings are replayed only when the key is still in `allowlist.py`. Unknown
keys and malformed rows are skipped.

### Fresh phone order

1. Install Termux and run `.github/setup.sh`.
2. Install the apps from Play Store, F-Droid, and Obtainium.
3. Run `python3 android/restore.py --apply`.
4. Run `.github/setup-tasker.sh` from the host to import Tasker and grant its
   restricted permissions.
5. Optionally run `python3 android/restore.py --only packages --apply` to
   reproduce the disabled and uninstalled system apps.

## Privacy

The `apps-*.txt` files reveal which apps are installed. Remove them before
committing if you do not want that in this repository.

Wi-Fi passwords and Bluetooth link keys cannot be read without root. Re-add
those networks and pairings manually.

## Tests

```sh
uv run --with pytest --with hypothesis pytest -q android/tests
```
