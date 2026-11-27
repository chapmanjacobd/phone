# Defined interactively
function folders.empty.delete
    if set -q argv[1]
        $argv
    end

    find . -type d -empty -delete
end
