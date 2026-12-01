# Defined interactively
function pygdb --wraps='gdb'
    gdb --arg (command -v python3) $argv
end
