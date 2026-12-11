# Defined interactively
function human.from.unix_timestamp --wraps='date'
    date -d @$argv
end
