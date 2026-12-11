# Defined interactively
function file.lines.dedupe.stdin --argument dest
    # the unique sponge -- har har
    cat - $dest | awk '!seen[$0]++' | sponge $dest
end
