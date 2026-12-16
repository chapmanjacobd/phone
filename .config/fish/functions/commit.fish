# Defined interactively
function commit --wraps='git'
    if test (git status --porcelain | count) -eq 0
        git reword "$argv"
    else if count $argv >/dev/null
        git utccommit -m "$argv"
    else
        git utccommit
    end
end
