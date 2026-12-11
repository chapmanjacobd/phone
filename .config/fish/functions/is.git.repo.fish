function is.git.repo --description 'Succeed when the directory (default: here) is inside a git working tree'
    if test (count $argv) -eq 0
        test -d .git
    else
        test -d "$argv/.git"
    end
end
