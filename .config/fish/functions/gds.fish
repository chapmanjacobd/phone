# Defined interactively
function gds
    git diff --staged
    git diff --staged --stat
    git status --untracked-files
    # git add --intent-to-add . &
end
