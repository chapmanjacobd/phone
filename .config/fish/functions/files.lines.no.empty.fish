# Defined via `source`
function files.lines.no.empty
    rg -N "\S" $argv
end
