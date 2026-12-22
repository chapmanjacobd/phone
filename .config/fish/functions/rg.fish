# Defined interactively
function rg
    command rg -i --no-heading --no-line-number --hidden --glob '!.git' --max-columns=(tput cols) --max-columns-preview $argv
end
