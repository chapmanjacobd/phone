# Defined interactively
function tmux.append.window --wraps='tmux'
    if test -t 0
        tmux new-window -d -- fish -c (string join -- ' ' (string escape -- $argv))
    else
        while read -l cmd
            tmux new-window -d -- $cmd
        end
    end
end
