function wipp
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
    echo
    git-wip-message --staged
    if count $argv >/dev/null; or confirm
        git commit -m "$(git-wip-message --staged)"
        git pull
        git push
    end
end
