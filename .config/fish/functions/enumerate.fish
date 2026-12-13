# Defined interactively
function enumerate
    set -l count 1
    for arg in $argv
        printf '%d\t%s\n' $count "$arg"
        set count (math $count + 1)
    end
end
