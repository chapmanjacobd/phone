# Defined interactively
function ls -w eza
    if status --is-interactive
        if is.git.repo $argv; and not string match -q '/net/*' $argv; and not string match -q '/net/*' $PWD
            eza --git --long --header --classify --sort=type --group-directories-first $argv
        else
            eza --long --header --classify --sort=none --group-directories-first $argv
        end
    else
        command ls --sort=none $argv
    end
end
