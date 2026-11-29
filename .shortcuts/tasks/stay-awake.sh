#!/data/data/com.termux/files/usr/bin/sh
# Set Android's stay-awake-while-plugged-in flag through Shizuku.
set -eu

case ${1:-} in
    true|false) ;;
    *)
        echo "usage: stay-awake.sh true|false" >&2
        exit 2
        ;;
esac

rish=${RISH:-}
if [ -z "$rish" ]; then
    rish=$(command -v rish || true)
fi
if [ -z "$rish" ]; then
    rish=$HOME/bin/rish
fi
if [ ! -x "$rish" ]; then
    echo "rish is not executable: $rish" >&2
    exit 1
fi

printf '%s\n' "svc power stayon $1" | "$rish"
