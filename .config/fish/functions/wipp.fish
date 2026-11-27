function wipp
    if test (pwd) = /data/data/com.termux/files/home
        for func in ~/.config/fish/functions/*.fish
            fish_indent -w $func
        end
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
