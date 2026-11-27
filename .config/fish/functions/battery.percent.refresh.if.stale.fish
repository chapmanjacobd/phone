function battery.percent.refresh.if.stale --description 'Refresh the Termux battery cache when it is old'
    set --local bat_file /sys/class/power_supply/BAT*/capacity
    if test -e "$bat_file"
        return
    end

    if not command -sq termux-battery-status
        return
    end

    set -l cache $HOME/.cache/fish/battery-percent
    if test -s $cache
        set -l age (math (date +%s) - (stat -c %Y $cache))
        test $age -lt 300; and return
    end

    # Fish functions cannot be disowned, so use an external fish process for
    # the background refresh.
    fish -c 'battery.percent.refresh' >/dev/null 2>&1 &
    disown $last_pid
end
