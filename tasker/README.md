# Tasker

`tasker.xml` is a sanitized Tasker data backup. It tracks profiles, tasks, and
project membership in git. Device identifiers such as Bluetooth MAC addresses
are replaced with stable tokens like `{{BT_MAC_1}}`.

The real values live in an untracked file next to the backup:

```sh
tasker/secrets.json
```

The first `capture` or `sanitize` creates this file with mode `600`. Never
commit it. It must contain the versioned `{"version": 1, "values": {...}}`
form; an older plain mapping is rejected.

To bootstrap on a phone that already has a Tasker backup, run
`capture --no-refresh`. It reads the existing backup without needing the
backup-action UUID and creates `secrets.json` from it. A completely fresh
phone needs a raw backup to `sanitize`, or a copy of `secrets.json` from
private storage; `capture` cannot create the first secrets file by itself.

The secrets file also holds the random UUID action names for the backup and
full-restore intents. Keeping those out of the tracked XML means other apps
cannot read or guess the triggers. `capture` adds new values but never removes
old ones; `python3 tasker/tasker.py secrets-prune` drops tokens the tracked XML
no longer references.

Rendered backup and restore files live under
`/data/data/com.termux/files/home/.local/state/tasker/` on the phone. Tasker
runs as a different UID and cannot read Termux's private home, so the on-device
tasks use the Termux:Tasker plugin to exchange a randomly named shared-storage
handoff file and delete it immediately. The canonical files never stay on
shared storage.

## Initial setup

On a fresh phone, restore the tracked config with `restore.py` first (see
below), then run:

```sh
python3 tasker/tasker.py capture
```

`capture` asks the phone for a fresh backup through the secret UUID action,
reads `/data/data/com.termux/files/home/.local/state/tasker/backup.xml`,
replaces secrets, writes `tasker/tasker.xml`, updates `tasker/secrets.json`,
and deletes the rendered backup from the phone. Pass `--keep-backup` to leave
the rendered file in place.

Tasker also exports a `<Variable>` record for each global that currently holds
a value and `<Setting>` records for its own preferences. Those are runtime and
version-dependent state, not automation configuration: date guards, last-run
markers, and preference ordering change constantly, and Tasker does not export
the same set every time. `capture`, `diff`, `apply`, and `sanitize` drop both
record types, so the tracked file only describes profiles, scenes, and tasks.
The actions still refer to variables by name and recreate them on the phone.

To sanitize a local copy instead:

```sh
python3 tasker/tasker.py sanitize backup.xml -o tasker/tasker.xml
```

## Common commands

```sh
# Apply the tracked config through the UUID restore trigger, then verify it
# with a fresh backup and remove the rendered files from the phone.
python3 tasker/tasker.py apply

# See what changed on the phone since the last capture (triggers a backup).
python3 tasker/tasker.py diff

# Use the last backup instead of asking Tasker for a fresh one.
python3 tasker/tasker.py --no-refresh diff

# Verify that the tracked file contains no device secrets.
python3 tasker/tasker.py check

# Drop secrets that the tracked config no longer references.
python3 tasker/tasker.py secrets-prune

# Render the tracked config, import it as a project, and delete the render.
python3 tasker/tasker.py push

# Same, but over USB with adb instead of ssh.
python3 tasker/tasker.py --transport adb push
```

Tasker cannot import a full data backup from an exported activity. `push`
therefore renders a project export (`.prj.xml`), imports it, and deletes the
rendered file so the real identifiers do not stay on shared storage. Use
`--keep-project` to leave it for inspection or `--no-import` to only upload it.
When adb is connected, `push` also taps through Tasker's import dialog even if
the launch itself used SSH. `apply` uses the on-device `Restore Tasker Config`
task instead, which is the fast path for replacing the full configuration.

A fresh Tasker install does not have that task or its UUID trigger yet, so
`setup-tasker.sh` runs `has-restore-trigger` first: without the trigger it
imports the project with `push`, and with the trigger it replaces the whole
configuration with `apply`. The probe reads Tasker's registered broadcast
filters from `dumpsys`, so it does not need Tasker's external access setting.

The backup and restore triggers, and the `am broadcast` test commands below,
are ordinary broadcasts delivered to `Intent Received` profiles. They do not
need Tasker's **Preferences → Misc → Allow External Access** setting; this
phone has that setting off and the triggers work. That setting gates apps that
invoke a named Tasker task through Tasker's external API. An “External Access
Denied” notification therefore comes from some other app using that API, not
from these broadcasts and not from the Tasker Settings helper APK.

`diff` and `capture` trigger a fresh backup by default and delete
it afterward; use `--keep-backup` to inspect it. `--wait` controls how long to
wait after triggering a Tasker action (default 5 seconds). `apply` waits at
least 10 seconds because the full restore takes longer than a backup.

`apply`, `diff`, and `capture` read Termux app-private files, so they
need the default `--transport ssh`. `push` still works over adb because project
imports use shared storage.

Termux cannot unlink Tasker-owned handoff files on shared storage because of
Android scoped storage, so SSH cleanup falls back to adb. When several adb
devices are connected, the fallback matches the SSH phone by product identity
and prefers its USB transport. Use `--adb-serial` or `ANDROID_SERIAL` to choose
a device explicitly (for example, `--adb-serial emulator-5554`).

## State files

Runtime state lives under `~/.local/state/tasker/`. The fish helpers also
honor `$XDG_STATE_HOME/tasker/`. The JSON files are written through a temporary file
with `fsync` and an atomic rename, and each read-modify-write holds a sidecar
`.lock` file. Timestamps use `null` for "never"; older `0.0` sentinels are
migrated on load. A state file written by a newer helper version is refused
rather than overwritten.

The append-only `wake-reasons.jsonl`, `screen-off-drain.jsonl`, and
`errors.jsonl` files are not rotated; remove them manually if they grow too
large. `notif clear` compacts the notification database after deleting rows.

## Tests

The tests check that every fish command and `.shortcuts` executable referenced
by `tasker.xml` exists in this repository. Run them after renaming helpers:

```sh
uv run --with pytest --with hypothesis pytest -q tasker/tests
```

## Running Tasks notification

Tasker automations are hidden from the Running Tasks notification by default:
profiles set `Hide In Notification` (`flags` 11) and tasks set `Show In
Notification` to false. That covers the nightly imports, battery checks,
morning restore and brightness resets, package delivery, ADB stay awake, Sunrise
Google Home, Tailscale on boot, the tailnet watchdog, the every-3-days reboot,
and the screen-off drain and wake guard work.

The only visible tasks are the Bluetooth music playback actions:
`OtherMusic`, `MusicOff`, `Next Music`, and `SSH Music Next`. Their profiles
(`TravelMusic`, `NextMusic`, and `SSH NextMusic`) stay visible too. Add
`showinnot` and `flags` back only when a notification from another automation
is explicitly wanted.

## Fast full restore with a UUID trigger

`push` imports a project, and Tasker refuses to replace a profile or task whose
name already exists. The tracked config therefore includes a `Restore Tasker
Config` task. The `Restore Tasker Config` profile matches a random UUID action
stored in `tasker/secrets.json`, so the trigger is not in the tracked XML and
cannot be read or guessed from it.

The task asks the Termux:Tasker plugin to copy
`/data/data/com.termux/files/home/.local/state/tasker/restore.xml` to a random
shared temp, reads that temp, deletes it, and imports the configuration. This
keeps the canonical rendered file in Termux's private home and leaves the temp
on shared storage only for the handoff.

```sh
python3 tasker/tasker.py apply
```

`apply` renders the tracked config, uploads it, broadcasts the UUID action,
waits at least 10 seconds, then triggers a fresh backup and compares it with
the tracked config. Tasker reloads the configuration in its existing process,
so there is no process restart to poll. On success it deletes the rendered
restore and backup files from the phone. If verification fails it keeps the
private rendered restore and prints its path, so the result can be inspected
and retried. If the task is not installed yet, bootstrap it with `restore.py`.

## Bootstrap full restore with rish

With Shizuku running, `restore.py` drives Tasker's `Data > Restore` screen
through `rish`:

```sh
python3 tasker/restore.py
python3 tasker/restore.py path/to/backup.xml
```

With no file argument, it renders `tasker/tasker.xml` with `secrets.json` and
restores that. It copies the backup to
`/storage/emulated/0/tasker-restore.xml` before the file picker opens. Run it
on the phone; it needs `rish` in `PATH` and Shizuku running. It sets
`svc power stayon true` while restoring and restores the previous value
afterward. Pass `--no-stay-awake` to skip that. The copied restore file is
deleted after the restore; pass `--keep-backup` to leave it on shared storage
for debugging. `--dry-run` renders to a private file under
`~/.local/state/tasker/` instead of shared storage.

## ADB stay awake

The tracked config contains:

- Profile `ADB Stay Awake` (USB debugging on, 07:00-22:59)
- Profile `ADB Wi-Fi Stay Awake` (wireless debugging on, 07:00-22:59)
- Profile `ADB Stay Awake Off` (23:00-23:59)
- Task `ADB Stay Awake On` (sets `stay_on_while_plugged_in` to 15)
- Task `ADB Stay Awake Off` (sets `stay_on_while_plugged_in` to 0)

While `global adb_enabled` or `global adb_wifi_enabled` is 1 during the day,
the phone keeps the screen on while it is plugged in. The flag does not wake a
sleeping screen by itself. At 23:00 the off profile clears it for the night,
and the 07:00 time window re-arms it the next morning if ADB is still enabled.
Turning ADB off during the day does not clear the flag early; the nightly
profile owns the reset.

The tasks use Tasker's `Custom Setting` action with the global setting, so they
do not need Termux, `rish`, or Shizuku. `.github/setup-tasker.sh` grants
`WRITE_SECURE_SETTINGS` and installs the `Tasker Settings` helper app. Current
Tasker versions on Android 14+ delegate `Custom Setting` to that helper; without
it the action fails with `Can't run Custom Setting with Tasker Settings`.

Inspect the result with:

```sh
adb shell settings get global stay_on_while_plugged_in
```

## Sunrise Google Home

The tracked config contains:

- Profile `Sunrise Google Home` (Sat/Sun, 09:00-11:00 every 15 minutes, Display On)
- Task `Sunrise Google Home` (opens the Google Home Automations page once per date)
- Profile `Sunrise Google Home Test` (manual intent trigger)
- Task `Sunrise Google Home Test` (opens the page without the date guard)

Google Home does not expose an intent that starts a named automation, so the
task opens the Automations page with Tasker's `Browse URL` action and leaves the
`Sunrise` tile for you to tap. Browse URL reuses the running app; if Google Home
is already showing a routine settings page, back out to the list. The task no
longer force-stops the app.

The `%SUNRISE_DATE` guard records the date the page was opened, not the date
the tile was tapped. That keeps the 15-minute ticks from reopening the app all
morning; if you miss it, clear `%SUNRISE_DATE` and the next tick will open the
page again. The profile and task are hidden from the Running Tasks
notification. No Shizuku or `rish` is needed.

Trigger the page without waiting for the weekend window:

```sh
adb shell am broadcast -a com.chapmanjacobd.phone.SUNRISE_TEST
```

## Airplane mode automation

The tracked config contains:

- Profile `Night Charge Airplane` (23:00-06:00 while charging)
- Task `Night Charge Airplane On` (Airplane Mode on)
- Task `Night Charge Airplane Off` (Airplane Mode off)
- Manual `Intent Received` triggers for testing:
  - `com.chapmanjacobd.phone.AIRPLANE_ON`
  - `com.chapmanjacobd.phone.AIRPLANE_OFF`

Backup and full-restore triggers use random UUID actions from
`tasker/secrets.json`. Use `tasker.py` to fire them instead of typing an action
name.

Tasker can toggle Airplane Mode with `WRITE_SECURE_SETTINGS`, which
`.github/setup-tasker.sh` grants. It may also use Shizuku or ADB Wi-Fi when one
is available. Shizuku is still started for the screen-off drain and the
wake-guard logcat read. If the airplane action fails, check the
`WRITE_SECURE_SETTINGS` grant first, then restart Shizuku.

## Package delivery alert

The tracked config contains:

- Profile `Package Delivery Email` (Notification event)
- Task `Package Delivery From Notification` (passes the notification fields on)
- Task `Package Delivery Alert` (filters and plays the sound)
- Profile `Package Delivery Test` (manual intent trigger)
- Task `Package Delivery Test` (sample `USPS` / delivered alert)

It only reacts to Gmail notifications between 08:00 and 23:00, any day of the
week. Outside that window the profile stays inactive, so a late-night delivery
email does not play the alert. Within the window it only matches Gmail
notifications whose title + text contain the whole word `delivered`. `out for
delivery` and subjects that merely contain `delivery` do not match. On a match it plays a generated `Truck reversing beep` warning on the
media stream, temporarily raising media volume to maximum and restoring the
previous level afterward.

The profile leaves Tasker's Owner Application field empty and the task checks
`%evtprm1` against `com.google.android.gm` itself. That is deliberate: the
Owner Application field did not match the notifications used while testing,
while the task-side package check did. The profile therefore wakes for every
notification, but the task exits immediately unless the package is Gmail and
the title + text contain `delivered`.

Tasker does not post a second notification. The Gmail notification is already
the corresponding notification, and tapping it opens that specific email
thread. The automation only adds the short sound.

The tasks set `Show In Notification` to false and the profiles set
`Hide In Notification`, so neither the task nor the profile flashes in Tasker's
Running Tasks notification.

Tasker's notification listener must be enabled. `.github/setup-tasker.sh` does
this over USB; manually:

```sh
adb shell cmd notification allow_listener \
  net.dinglisch.android.taskerm/net.dinglisch.android.taskerm.NotificationListenerService
```

Trigger the sample alert without waiting for a real email:

```sh
adb shell am broadcast -a com.chapmanjacobd.phone.PACKAGE_DELIVERY_TEST
```

The `Play Ringtone` action uses the MediaStore title `Truck reversing beep`,
which points at
`/storage/emulated/0/Notifications/truck-reversing-beep.ogg` on this phone. The
generated sound is tracked at `tasker/sounds/truck-reversing-beep.ogg` and
`.github/setup-tasker.sh` pushes and rescans it. It follows the reference
recording's ~1.13 kHz pitch and one-second pulse spacing. When no Bluetooth
device is connected, the task saves `%VOLM` and raises media volume to 12 (40%
of the device's 30 steps) only when the current level is lower; higher levels
are left alone. It plays the sound, waits three seconds, then restores the saved
level if it changed anything. While Bluetooth is connected, it plays at the
device's remembered volume and leaves media volume untouched.

## Per-device media volume

The tracked config contains:

- Profile `BT Volume Memory` (BT Connection event)
- Task `BT Volume Change` (connects or disconnects the active device)

The task uses the `bt.volume` fish helper to remember the last media volume for
each Bluetooth MAC address in
`~/.local/state/tasker/bt-volume.json`. It also stores the speaker level that
was active before the connection so disconnecting can put it back.

On connect the helper saves the current speaker level, lowers media volume to
zero immediately, then polls the media volume until it becomes non-zero. Tasker
fires the BT Connection event before Android finishes switching the media
route, so a non-zero reading means the headset is now the active route and the
helper can apply that device's remembered level. If the reading never changes,
the poll times out and the helper applies the remembered level anyway.

On disconnect the helper saves the headset's current level first, then polls
until media volume reads zero, which means Android has routed audio back to the
phone speaker (still muted from the connect step). It then restores the speaker
level saved at connect. A device that was never connected falls back to the
daytime default of 12.

Polls run every half second for up to five seconds. The helper records which
device it is currently managing, so a repeated connect event for the same
device does not overwrite the saved speaker level. `BT_VOLUME_POLL_INTERVAL`
and `BT_VOLUME_POLL_ATTEMPTS` override the timing for debugging.

Between 23:00 and 07:00 the helper caps both remembered and speaker volume at 5
so a device that reconnects during Quiet Hours does not override the quiet
level. The stored value itself is not changed; the daytime level comes back
after the cap ends.

Seed or inspect a device without waiting for a connection:

```sh
bt.volume set AA:BB:CC:DD:EE:FF 26
bt.volume get AA:BB:CC:DD:EE:FF
bt.volume connect AA:BB:CC:DD:EE:FF
bt.volume disconnect AA:BB:CC:DD:EE:FF
bt.volume list
```

`list` omits the helper's internal `speaker` and `connected` entries.

`OtherMusic` and `MusicOff` no longer set media volume; the connection profile
owns it. `Quiet Hours` keeps its content-specific level. The package-delivery
alert still raises the speaker level for the beep, but leaves media volume
alone while Bluetooth is connected.

## Morning restore

The tracked config contains:

- Profile `Morning Restore` (Display Unlocked, 07:00-23:59)
- Task `Morning Restore` (runs once per date)

On the first unlock after 07:00 the task restores media volume to the connected
Bluetooth device's remembered level, or to 5 when the phone speaker is in use.
A date guard in `%MORNING_DATE` keeps later unlocks that day from repeating it.

## Morning brightness

The tracked config contains:

- Profile `Charger Off Brightness` (Power disconnected)
- Task `Charger Off Brightness` (reads Extra Dim before resetting)
- Profile `Late Morning Brightness` (10:00-10:02)
- Task `Late Morning Brightness` (runs once per date)
- Task `Brightness Reset` (shared reset sequence)

`Brightness Reset` temporarily disables auto-brightness, sets the display
brightness to 1 with Tasker's low-level safeguard disabled, turns Extra Dim off,
waits one second, and re-enables auto-brightness. Disabling it first lets Android
recalibrate from the new lighting instead of immediately overriding the reset.

`Charger Off Brightness` runs when the charger disconnects. It reads the secure
setting `reduce_bright_colors_activated` and calls `Brightness Reset` only when
Extra Dim is on, so unplugging after the nightly dim restores the screen
immediately.

`Late Morning Brightness` is the fallback for a phone that stays on the charger
past 10:00. It checks the same setting and skips the reset when Extra Dim is
already off. A date guard in `%BRIGHTNESS_DATE` prevents a second reset that
day.

## Night charge ExtraDim

The tracked config contains:

- Profile `Night Charge ExtraDim` (Power connected, 22:30-04:00)
- Task `ExtraDimOn` (minimum brightness and `reduce_bright_colors_activated`)

The profile runs `ExtraDimOn` once when the phone starts charging inside the
window. It also runs at 22:30 if the phone is already charging. Reconnecting
inside the window reapplies the same setting. The task disables auto-brightness,
sets the display brightness to 1, and enables Extra Dim. `Charger Off Brightness`
resets the screen when the charger disconnects, and `Late Morning Brightness`
does the same at 10:00 if the phone is still charging.

Tasker's Display Brightness range is 0-255. Level 0 and level 1 both clamp to
the panel's hardware minimum on this phone (about 0.00085 normalized), so the
task uses 1: it is the ordinary minimum step and matches `Brightness Reset`.

The profile is hidden from Tasker's Running Tasks notification. `ExtraDimOn`
and `ExtraDimOff` are hidden there too, so the nightly dim and the morning
cleanup do not flash a task entry.

## Battery protection

The tracked config contains:

- Profile `Battery Protection` (Power connected)
- Profile `Battery Protection Morning` (06:00-07:00)
- Task `Battery Protection Check` (sets the 80% cap or full charge)
- Profile `Battery Protection Unplugged` (Power disconnected)
- Task `Battery Protection Cap` (restores the 80% cap)
- Profile `Battery Protection Test` (manual intent trigger)

The phone's Battery protection mode is stored in the secure setting
`security_pc_secure_protect_mode_key`: `0` is Charge fully, `1` is Intelligent
charging, and `2` is Battery protection, which stops charging at 80%. The
Power-connected profile runs the check once when charging starts. The morning
profile sets Charge fully at 06:00 and restores the cap at 07:00, so the battery
tops up to 100% during the last hour before the morning routine. Disconnecting
the charger restores the cap. Change the `%TIME` bounds in
`Battery Protection Check` and the morning profile to match a different wake
time.

Trigger the check without waiting for the morning window:

```sh
adb shell am broadcast -a com.chapmanjacobd.phone.BATTERY_PROTECTION_TEST
```

## Screen-off battery drain

The tracked config contains:

- Profile `Screen-off Drain` (every 15 minutes)
- Profile `Screen-off Drain Arm` (Display Off event)
- Profile `Screen-off Drain Test` (manual intent trigger)
- Task `Screen-off Drain Poll` (runs the helper and posts a notification)
- Task `Screen-off Drain Arm` (runs the poll on Display Off)
- Task `Screen-off Drain Test` (dry run)

HyperOS and Android already keep per-UID power estimates in batterystats.
`dumpsys batterystats --usage` exposes them by state, including an
`(on battery, screen off/doze)` line for each UID. The helper reads that line,
which is the same estimate the battery settings page shows, instead of adding
another CPU sampler.

When the display turns off, the arm profile records a baseline. The 15-minute
check skips the helper while the screen is on, then waits until the baseline is
at least 30 minutes old before comparing the current estimates with it. Third-party apps that added at least 5 mAh are
force-stopped, highest first, at most three per check. The baseline then moves
forward, so the next check only sees new drain, and the notification reports
the interval that delta covers, for example `12.4 mAh in 31m`. Android can
defer the 15-minute tick in deep doze; the helper uses the real screen-off
duration from `dumpsys power`, so it acts at the next wake instead of
restarting the wait. If a build does not expose per-state estimates, the poll
prints an `error` line and stops nothing. The same fail-closed rule applies when
`dumpsys battery` has no charger flags or `dumpsys audio` has no player state;
a partial read is reported instead of being treated as unplugged or media-free.
The task clears `%stdout` before the plugin action so a quiet poll does not post
a literal `%stdout` notification.

`am force-stop` needs Shizuku and `rish`
just like the airplane-mode action. `.github/setup-tasker.sh` adds Shizuku,
Termux, and Tasker to the Doze whitelist. If the Shizuku connection fails, the
helper skips the slow `rish` retry for 30 minutes and posts at most one `error`
notification per hour. `python3 tasker/screen_off_drain.py reset` clears that
backoff as well as the current window, so the next poll retries immediately
after you start Shizuku. Termux itself must be authorized in Shizuku. If `rish`
reports that the connection was blocked, open Shizuku and re-authorize Termux.

Shizuku 13.6 removed the old `start.sh` helper. The starter is now
`libshizuku.so` inside the installed APK. `.github/setup-tasker.sh` copies it to
`/data/local/tmp/shizuku` and runs that path, which stays valid across app
updates. Without a running Shizuku, start it over ADB:

```sh
adb shell /data/local/tmp/shizuku
```

or use the command the Shizuku app shows under `Start by connecting to a
computer`. On Android 13+ with Shizuku 13.6+, enable `Start on boot` and pair
wireless debugging on a trusted Wi-Fi network; Shizuku then restarts itself
after a reboot without a computer. Without ADB or that trusted-WLAN pairing,
nothing on the phone can start it, because the start itself needs ADB privilege.

Termux (including the Termux:API, Tasker, Boot, Widget, and X11 packages),
Tasker, Shizuku, BasicSync, Tailscale, and the system clock are allowlisted by
default. Any app with an active media or call player is also skipped, so music
and podcasts keep playing. System apps are never considered because only `pm
list packages -3` packages are mapped. A force-stopped messaging app stops
receiving notifications until it is opened again; add it to the allowlist if
that matters. Add any third-party alarm or reminder app too.

The state file is
`/data/data/com.termux/files/home/.local/state/tasker/screen-off-drain.json`.
The Tasker action runs `.shortcuts/tasks/screen-off-drain.sh`, which defaults
to the repo at `$HOME`. Set `SCREEN_OFF_DRAIN_REPO` if the checkout lives
somewhere else.

Inspect the current ranking and manage the allowlist from the phone:

```sh
python3 tasker/screen_off_drain.py ranking
python3 tasker/screen_off_drain.py status
python3 tasker/screen_off_drain.py allow com.example.app
python3 tasker/screen_off_drain.py unallow com.example.app
python3 tasker/screen_off_drain.py reset
python3 tasker/screen_off_drain.py history 20
```

Every executed check appends one JSON line to
`~/.local/state/tasker/screen-off-drain.jsonl`, and collector failures are
logged too. A record carries the timestamp, the events that were printed, the
screen-off duration, the interval between checks, and whether it was a
dry run. `history` prints the raw JSONL records so you can tell whether the
helper is actually finding and stopping anything.

Use `poll --dry-run --force` to see what would be stopped without stopping
anything. `--force` skips the timing guards and is refused without `--dry-run`;
when no baseline exists it reports the phone's cumulative estimate and labels
it `cumulative`. Tune `--min-mah`, `--min-idle`, `--min-window`, and
`--max-kills` on the `poll` action in `Screen-off Drain Poll`.

Trigger the dry run without waiting for a screen-off window:

```sh
adb shell am broadcast -a com.chapmanjacobd.phone.SCREEN_OFF_DRAIN_TEST
```

## Screen wake guard

The tracked config contains:

- Profile `Screen Wake Guard` (Display On event)
- Profile `Screen Wake Guard Test` (manual intent trigger)
- Task `Screen Wake Guard` (reads the wake reason, records machine wakes)
- Task `Screen Wake Guard Test` (reports the classification)

Android logs why it left doze in the system log buffer:

```text
PowerManagerService: Waking up from Dozing (uid=1000,
  reason=WAKE_REASON_PLUGGED_IN,
  details=android.server.power:PLUGGED:true)...
```

The profile is a Display On event. The task runs
`.shortcuts/tasks/wake-guard.sh classify --local --record-only`, which reads the
newest wake line from the system log and maps the reason. It reads the whole
buffer rather than filtering on one log tag because HyperOS logs wake reasons
under `PowerManagerServiceImpl` as well as `PowerManagerService`.
`.github/setup-tasker.sh` grants Termux `READ_LOGS`, so the helper reads the log
with the local shell. If the read fails it falls back to `rish`. A local read
that finds no wake line retries once after one second, because logd can lag the
Display On event. In record-only mode a machine wake is logged as `would-block`
and the screen is left alone. An unreadable record keeps the matching
power/wake/screen lines in `log_tail`, along with `lookback` and `source`, so a
missing line can be told apart from a wake format the parser does not know.

Allowed reasons are power button, tap, lift, camera launch, biometric, and wake
key. A vendor fingerprint unlock that reports `WAKE_REASON_UNKNOWN` with
`android.policy:FINGERPRINT` in the details is allowed too. Application wakes
stay on only when the details mark a full-screen alarm or call intent
(`com.android.systemui:full_screen_intent`); shell and other application wakes
are treated as machine wakes. Plugged-in, lid, unfold, tilt, gesture, motion,
other unknown, display group, dream finish, HDMI, and dock are treated as
machine wakes. Notification wakes are already disabled
(`wakeup_for_keyguard_notification=0`). Always-on Display is off
(`doze_always_on=0`).

Enforcement is paused while the wake reasons are collected. The sleep step is
still in the task behind the `^block` condition; remove `--record-only` from the
classify arguments to turn the screen off with Tasker's `Turn Off` action. If
the logcat read fails the screen stays on and the task reports the failure.
Logcat read errors are rate-limited to one notification per hour.

When enforcement is on, Tasker-initiated screen-offs are capped at five per
minute. Any further machine wake inside that minute is left alone and logged,
so an app that keeps waking the screen cannot turn the guard into a wake/sleep
loop. Record-only mode does not use the cap because it never sleeps.

Tasker's Device Administrator is intentionally not enabled. It changed the lock
screen and broke fingerprint unlock on this phone. The sleep step uses Tasker's
`Turn Off` action, which does not need Device Administrator. The system log read
uses Termux's `READ_LOGS` grant, with `rish` only as a fallback.

`double_tap_to_wake` and `gesture_wakeup` are user gestures. The guard allows
tap/lift reasons but blocks `WAKE_REASON_GESTURE`; turn those system settings
off if you do not want the gestures at all.

Every wake is appended to
`/data/data/com.termux/files/home/.local/state/tasker/wake-reasons.jsonl`,
including the application wakes that stay on, the machine wakes that were only
recorded as `would-block`, and the wakes whose reason could not be read. User
wakes are recorded too so the log shows what the guard saw and what it did. The
Tasker action defaults to the repo at `$HOME`; set `WAKE_GUARD_REPO` if the
checkout lives somewhere else.

Inspect and tune the guard from the phone:

```sh
python3 tasker/screen_wake_guard.py history 20
python3 tasker/screen_wake_guard.py status
python3 tasker/screen_wake_guard.py allow-reason WAKE_REASON_GESTURE
python3 tasker/screen_wake_guard.py block-unknown false
python3 tasker/screen_wake_guard.py enable false
```

See which non-user wakes happen most often each week:

```sh
# All recorded weeks, ten most common reasons per week.
python3 tasker/screen_wake_guard.py stats

# The last four weeks, five reasons per week.
python3 tasker/screen_wake_guard.py stats --weeks 4 --limit 5

# Machine-readable counts for other tooling.
python3 tasker/screen_wake_guard.py stats --json
```

`stats` uses local ISO weeks, Monday through Sunday. It excludes power-button,
tap, lift, camera, biometric, fingerprint, and other user wakes, and full-screen
alarm or call wakes, but keeps other application wakes because an app started
them. Wakes whose reason could not be read appear as `unreadable`, which shows
how often the logcat read failed instead of a real wake cause.

The test intent runs the same local classifier with `--report --record-only`
and shows the result without consuming the screen-off rate limit. Trigger it
after a wake:

```sh
adb shell am broadcast -a com.chapmanjacobd.phone.WAKE_GUARD_TEST
```

## Notification archive

The tracked config contains:

- Profile `Notification Archive` (Notification event)
- Task `Notification Archive From Event` (copies the notification fields)
- Task `Notification Archive` (filters and appends a spool line)
- Profile `Notification Import` (03:10-03:12)
- Task `Notification Import` (runs `notif import`)
- Manual `Intent Received` triggers:
  - `com.chapmanjacobd.phone.NOTIF_ARCHIVE_TEST`
  - `com.chapmanjacobd.phone.NOTIF_IMPORT`

Tasker appends non-ignored notifications to
`/storage/emulated/0/Documents/.tasker-notifications.tsv` as timestamp, package, title,
and text. The archive task strips tabs and newlines before writing so each
notification stays on one line. `notif import` moves the spool into
`~/.local/state/tasker/notifications.db`, a SQLite FTS5 database, and deletes
the spool. The spool lives on shared storage until the import runs, so the
ignore list is the privacy boundary.

The importer passes every field to SQLite as a bound parameter, so quotes,
tabs, and SQL operators in a notification cannot change the statement. It
ignores duplicate records, resumes a `.importing` file left by an interrupted
run, and appends malformed lines to `notifications.tsv.bad` instead of dropping
them. The spool and database paths are shown by `notif spool` and `notif path`.

The ignore list is the regex in the `Notification Archive` task's first `If`
condition. It seeds Gmail, Google/AOSP/Samsung Messages, WhatsApp, Signal,
Telegram, Messenger, Instagram, Discord, Slack, Tinder, Bumble, Hinge, Grindr,
common banking and wallet packages, Outlook/Proton Mail, and Tasker itself. Add
or remove package names there.

Search the archive:

```sh
notif search package
notif tail 20
notif stats 30
notif clear 90
notif import
```

Trigger the archive and import without waiting:

```sh
adb shell am broadcast -a com.chapmanjacobd.phone.NOTIF_ARCHIVE_TEST
adb shell am broadcast -a com.chapmanjacobd.phone.NOTIF_IMPORT
```

## Error log

`errlog` appends structured errors to
`~/.local/state/tasker/errors.jsonl` and searches them:

```sh
errlog add tasker "something failed"
printf 'multi-line message\n' | errlog add --stdin tasker
errlog tail 20
errlog search failed
errlog stats
errlog clear
```

## Nightly BasicSync

The tracked config contains:

- Profile `Nightly BasicSync` (03:00-03:02 while battery level is 51-100%)
- Task `BasicSync Restart` (cycles Syncthing off and back into auto mode)
- Profile `BasicSync Test` (manual intent trigger)

BasicSync runs Syncthing on the phone. At 3am, when the battery is above 50%,
the task sends `STOP`, waits 15 seconds, then sends `AUTO_MODE`. That stops
Syncthing and lets BasicSync start it again under its normal auto-mode
conditions. The daily restart recovers a BasicSync service that was killed
earlier in the day without needing to detect whether it is actually stuck, and
it leaves BasicSync in auto mode.

BasicSync's own schedule repeats on a cycle rather than starting at a fixed
time of day, so the 3am trigger lives in Tasker. Enable `Allow remote control`
under BasicSync's Advanced settings once per install. The app ignores the
broadcast otherwise.

Trigger the start without waiting for 3am:

```sh
adb shell am broadcast -a com.chapmanjacobd.phone.BASICSYNC_TEST
```

## Tailscale on boot

The tracked config contains:

- Profile `Tailscale On Boot` (Device Boot)
- Profile `Tailscale On Boot Test` (manual intent trigger)
- Task `Tailscale On Boot`

Tailscale's own start-on-boot setting is not always enough on HyperOS: the app
can stay disconnected until it has been in the foreground for a few seconds.
The task therefore waits 20 seconds after boot, sends Tailscale's
`com.tailscale.ipn.CONNECT_VPN` broadcast, waits 15 seconds, opens
`com.tailscale.ipn.MainActivity` for 10 seconds, sends the broadcast again,
waits 5 seconds, and goes home. The brief foreground visit gives the VPN
service the start it needs without leaving the app covering the launcher.

No Shizuku or `rish` is involved. Tailscale's exported `IPNReceiver` accepts the
broadcast directly. The profile and task are hidden from the Running Tasks
notification.

Test the sequence without rebooting:

```sh
adb shell am broadcast -a com.chapmanjacobd.phone.TAILSCALE_TEST
```

If SSH is running over Tailscale, disconnect Tailscale before triggering the
test to check the reconnect path from a stopped tunnel.

## Tailnet watchdog

The tracked config contains:

- Profile `Tailnet Watchdog` (every 5 minutes)
- Profile `Tailnet Watchdog Test` (manual intent trigger)
- Task `Tailnet Watchdog Check`
- Task `Tailnet Watchdog Test`

`sshd` listens on the address in `tasker/tailnet-ip` (added by
`bin/sshd-wait-tailscale`), so losing that address also breaks SSH. When
Tailscale comes back, `sshd` can be left holding a dead listener; killing it
manually and letting runsv start it again fixes that. The watchdog does both
checks in one pass:

- If `ifconfig` no longer shows the address in `tasker/tailnet-ip`, it sends
  `com.tailscale.ipn.CONNECT_VPN` to Tailscale's exported `IPNReceiver`.
- If the address is present but port 8022 refuses a TCP connection, it finds
  the `sshd` daemon by its executable name and sends `SIGTERM`. runsv restarts
  it through `bin/sshd-wait-tailscale`. `sshd-session` children are left alone,
  so existing sessions survive.

`tasker/tailnet-ip` is the single tracked source for the address. It accepts an
IPv4 or IPv6 address. Update it, rerun `.github/setup.sh` to install the sshd
config, and restart the `sshd` service. `TAILNET_IP` and `--tailnet-ip` remain
temporary overrides.

The helper prints `ok`, `reconnect`, `restart`, or `error` lines. Tasker posts
a `Tailnet watchdog` notification only when an error line appears. The profile
and tasks are hidden from the Running Tasks notification.

Check it manually without changing anything:

```sh
python3 tasker/tailnet_watchdog.py check --dry-run
```

Run one pass for real:

```sh
python3 tasker/tailnet_watchdog.py check
```

Trigger the dry run through Tasker:

```sh
adb shell am broadcast -a com.chapmanjacobd.phone.TAILNET_WATCHDOG_TEST
```

The watchdog will reconnect Tailscale even if it was turned off on purpose.
Disable the `Tailnet Watchdog` profile when you want to stay disconnected. The
5-minute interval is the `repval` in the profile's Time context.

## Every-3-days reboot

The tracked config contains:

- Profile `Reboot Every 3 Days` (05:00-05:02)
- Profile `Reboot If Due Test` (manual intent trigger)
- Task `Reboot If Due`
- Task `Reboot If Due Test`

Tasker's Time context cannot repeat every few days, only every few minutes or
hours. The profile therefore checks once a day at 05:00. The task passes
Tasker's `%UPS` uptime to `tasker/reboot_if_due.py`, which compares the boot
date with today's date and only reboots after three calendar days. A reboot at
05:00 on day 3 resets the uptime, so the next check is on day 6. Using calendar
dates rather than a 72-hour minimum avoids skipping a day when the reboot takes
a few seconds to finish.

The reboot goes through Shizuku's `rish -c reboot`. On an unrooted phone that
is the only non-root path with Android's reboot permission. If Shizuku is not
running, the helper exits with status 2 instead of claiming a reboot, and the
task opens the Google Play system update screen
(`com.google.android.gms.update.SystemUpdateActivity`) so the user can restart.
A failed reboot posts a `Reboot if due` notification. With root, pass a
different shell:

```sh
python3 tasker/reboot_if_due.py check --shell 'su -c'
```

Check the schedule and the uptime calculation without rebooting:

```sh
python3 tasker/reboot_if_due.py check --dry-run
python3 tasker/reboot_if_due.py check --uptime 259200 --dry-run
```

Android denies Termux access to `/proc/uptime`, so manual runs use
`CLOCK_BOOTTIME`; Tasker passes its own `%UPS` value instead.

Trigger the same dry run through Tasker:

```sh
adb shell am broadcast -a com.chapmanjacobd.phone.REBOOT_IF_DUE_TEST
```

## Setup integration

- `.github/setup.sh` is the Termux-side installer. It renders the tracked XML
  to `/storage/emulated/0/tasker-restore.xml` when local secrets exist, so the
  phone's current config is not overwritten until the bootstrap restore is
  deliberate. `restore.py` deletes that copy afterward.
- `.github/setup-tasker.sh` is the host-side helper. With USB debugging enabled,
  it grants Tasker's restricted permissions and Termux's `READ_LOGS`, installs
  the `Tasker Settings` helper (or uses `TASKER_SETTINGS_APK`) for the
  `Custom Setting` actions, starts Shizuku
  for the screen-off drain, and imports the tracked project or adds missing
  profiles and tasks. The add-missing path runs over SSH because it reads the
  Termux-private backup; without SSH the helper imports the whole project over
  adb instead.

## Adding a new kind of secret

Add a pattern to `SECRET_PATTERNS` in `tasker/tasker.py`, add tests, and run:

```sh
uv run --with pytest --with hypothesis pytest -q tasker/tests
```
