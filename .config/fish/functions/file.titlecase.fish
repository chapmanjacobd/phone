# Defined via `source`
function file.titlecase --wraps='cat'
    if isatty stdin
        cat $argv | text.to.titlecase | sponge $argv
    else
        cat - | string trim | text.to.titlecase | lines.nonblank
    end
end
