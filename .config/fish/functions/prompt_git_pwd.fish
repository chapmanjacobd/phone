function prompt_git_pwd --description 'Show the cwd relative to the git repository root'
    set -q argv[1]
    or set argv (pwd -P)

    set -l reporoot (git rev-parse --show-toplevel 2>/dev/null)
    if test -z "$reporoot"
        echo $argv
        return
    end

    set -l label (basename "$reporoot")

    # A worktree at ~/.git-worktrees/<repo>/<branch> is labelled
    # <repo>:/, matching the main checkout, instead of just <branch>:/.
    set -l worktree_root "$HOME/.git-worktrees"
    if string match -q -- "$worktree_root/*" "$reporoot"
        set -l relative (string replace -r '^'(string escape --style=regex -- $worktree_root)'/' '' -- $reporoot)
        set label (string split -m1 / -- $relative)[1]
    end

    string replace // / (string replace -r '^'(string escape --style=regex -- $reporoot)'($|/)' "$label"':$1/' -- $argv)
end
