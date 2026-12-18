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

`setup.sh` installs the packages in `.github/apt_installed`,
`.github/pip_installed`, `.github/go_installed`, and
`.github/cargo_installed`, restores tracked `$PREFIX` files from
`.termux/prefix`, installs `.jobs/crontab`, and enables `sshd` and `crond`.
The `prefix.apply` Fish function reapplies the tracked SSHD overrides without
rerunning the full setup; APT invokes the same helper after package updates.

## Tasker

Tasker profiles and tasks are tracked in
[`tasker/tasker.xml`](../tasker/tasker.xml) with device secrets replaced by
tokens. See [tasker/README.md](../tasker/README.md) for the capture, restore,
and import workflow. After you enable USB debugging on the phone, run this from
the host to grant Tasker's restricted permissions, install the Tasker Settings
helper, start Shizuku, disable notification and app screen wakes, disable the
cached app freezer, and import the tracked project:

```sh
bash .github/setup-tasker.sh
```
