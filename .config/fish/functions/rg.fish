# Defined interactively
function rg
    command rg -i --no-heading --no-line-number --hidden --glob '!.git' $argv
end
