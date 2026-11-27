# phone
Phoneware

Install the latest [termux](https://github.com/termux/termux-app/releases)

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
