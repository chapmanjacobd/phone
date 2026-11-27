function battery.percent --description 'Print the current battery percentage'
    if set -q CONTAINER_ID; or set -q container
        return
    end

    set --local bat_file /sys/class/power_supply/BAT*/capacity
    if test -e "$bat_file"
        head -1 "$bat_file"
        return
    end

    if command -sq termux-battery-status
        termux-battery-status 2>/dev/null | jq .percentage
    end
end
