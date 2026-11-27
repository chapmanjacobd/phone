function battery.percent.refresh --description 'Refresh the cached Termux battery percentage'
    set -l cache $HOME/.cache/fish/battery-percent
    set -l tmp $cache.$fish_pid

    mkdir -p (path dirname $cache)

    set -l percentage (termux-battery-status 2>/dev/null | battery.percent.parse)
    if test -n "$percentage"
        printf '%s\n' $percentage >$tmp
        mv $tmp $cache
    else
        rm -f $tmp
    end
end
