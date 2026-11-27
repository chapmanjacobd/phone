# Defined interactively
function until.slowly
    while not fish -c (string join -- ' ' (string escape -- $argv))
        and sleep 1.4
    end
end
