function prompt_git_pwd --description 'Show the cwd relative to the git repository root'
    set -q argv[1]
    or set argv (pwd -P)

    set -l reporoot (git rev-parse --show-toplevel 2>/dev/null)
    if test -z "$reporoot"
        echo $argv
        return
    end

    string replace // / (string replace -r '^'"$reporoot"'($|/)' (basename "$reporoot"):'$1/' $argv)
end
