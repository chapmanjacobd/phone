# Defined interactively
function lines.dedupe
    awk '!seen[$0]++' "$argv"
end
