function battery.percent
    termux-battery-status | jq .percentage
end
