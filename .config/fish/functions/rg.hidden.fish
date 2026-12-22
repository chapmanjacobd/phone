# Defined interactively
function rg.hidden --wraps='rg'
    rg -uu --hidden --max-columns=0 $argv | rg '(/\.|^\.)'
end
