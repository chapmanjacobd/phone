# Defined interactively
function wip.commit.auto
    argparse y/yes -- $argv

    # Like cd: an optional directory argument selects the repository to commit.
    if test (count $argv) -gt 0
        cd $argv[1]
        or return
    end

    if count $argv >/dev/null
        $argv
    end

    git reset
    git add .
    git --no-pager diff HEAD
    git diff --stat HEAD
    echo
    git status
    echo $msg

    if set -q _flag_yes; or gum confirm --default=no
        set -l commit_oid (git commit-tree $tree_oid -p $parent_oid -S -m "$msg")
        git update-ref --create-reflog -m "wip.commit.auto: $msg" HEAD $commit_oid $parent_oid
        git pull
        git push
    end
end
