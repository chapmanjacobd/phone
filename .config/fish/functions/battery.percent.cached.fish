function battery.percent.cached --description 'Print the cached battery percentage used by prompts'
    if set -q CONTAINER_ID; or set -q container
        return
    end

    set --local bat_file /sys/class/power_supply/BAT*/capacity
    if test -e "$bat_file"
        head -1 "$bat_file"
        return
    end

    # Android blocks /sys/class/power_supply, so Termux has to ask the
    # termux-api app. That takes about a second, which is far too slow for a
    # prompt, so read the cache filled by battery.percent.refresh.if.stale.
    set -l cache $HOME/.cache/fish/battery-percent
    if test -s $cache
        head -1 $cache
    end
end
