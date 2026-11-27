# Defined via `source`
function sorted --wraps='sort'
    if isatty stdin
        sort --unique --stable --ignore-case $argv | sponge $argv
    else
        cat - | string trim | sort --unique --stable --ignore-case | files.lines.no.empty
    end
end
