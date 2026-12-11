# Defined via `source`
function lines.nonblank --wraps='rg'
    rg -N "\S" $argv
end
