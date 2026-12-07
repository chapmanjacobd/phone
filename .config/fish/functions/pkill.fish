# Defined via `source`
function pkill --description 'pkill with lb-style age filters'
    if test (count $argv) -eq 0
        set -l pids (ps.fzf)
        test -n "$pids"; and command pkill.py --pid (string join , $pids)
        return
    end

    command pkill.py $argv
end
