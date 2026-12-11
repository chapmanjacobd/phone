# Defined interactively
function ps.parent -w ps
    ps -o ppid --no-headers $argv | string trim
end
