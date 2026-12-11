# Defined interactively
function timers.log --wraps='log'
    log --user -u $argv
end
