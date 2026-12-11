# Defined interactively
function lines.column.right
    awk '{print $(NF-'(coalesce $argv 0)')}'
end
