# Defined interactively
function open
    xdg-open $argv & disown
    #disown (jobs -p)
    #exit
end
