# Defined interactively
function folders.empty.delete
    find $argv -type d -empty -delete
end
