function fish_prompt
    # Local Termux keeps the compact path-only prompt. Remote shells get the
    # desktop-style prompt with time, battery, and git status.
    if set -q SSH_TTY
        fish_prompt.desktop
        return
    end

    set -l last_status $status

    set -l normal (set_color normal)
    set -l usercolor (set_color $fish_color_user)

    set -l delim \U25BA
    # If we don't have unicode use a simpler delimiter
    string match -qi "*.utf-8" -- $LANG $LC_CTYPE $LC_ALL; or set delim ">"

    fish_is_root_user; and set delim "#"

    set -l cwd (set_color $fish_color_cwd)
    if command -sq cksum
        # randomized cwd color
        # We hash the physical PWD and turn that into a color. That means directories (usually) get different colors,
        # but every directory always gets the same color. It's deterministic.
        # We use cksum because 1. it's fast, 2. it's in POSIX, so it should be available everywhere.
        set -l shas (pwd -P | cksum | string split -f1 ' ' | math --base=hex | string sub -s 3 | string match -ra ..)
        set -l col 0x$shas[1..3]

    #__fish_print_pipestatus $pipestatus

    set -l color_cwd
    set -l prefix
    set -l suffix
    switch "$USER"
        case root toor
            if set -q fish_color_cwd_root
                set color_cwd $fish_color_cwd_root
            else
                set color_cwd $fish_color_cwd
            end
            # not #️⃣
            set suffix '#'
        case '*'
            set color_cwd $fish_color_cwd
            set suffix (random.emoji)
    end

    function prompt_git_pwd
        set -q argv[1]
        or set argv (pwd -P)

        set -l reporoot (git rev-parse --show-toplevel 2>/dev/null)
        set -l worktree_root "$HOME/.git-worktrees"
        set -l escaped_root (string escape --style=regex -- $reporoot)

        # A worktree at ~/.git-worktrees/<repo>/<branch> is labelled
        # <repo>:/, matching the main checkout, instead of just <branch>:/.
        set -l label (basename "$reporoot")
        if string match -q -- "$worktree_root/*" "$reporoot"
            set -l relative (string replace -r '^'(string escape --style=regex -- $worktree_root)'/' '' -- $reporoot)
            set label (string split -m1 / -- $relative)[1]
        end
        set -l col (string replace 0x '' $col | string pad -c 0 -w 2 | string join "")

        set cwd (set_color $col)
    end

    # Only show host if in SSH or container
    # Store this in a global variable because it's slow and unchanging
    if not set -q prompt_host
        set -g prompt_host ""
        if set -q SSH_TTY
            or begin
                command -sq systemd-detect-virt
                and systemd-detect-virt -q
            end
            set prompt_host $usercolor$USER$normal@(set_color $fish_color_host)phone$normal":"
        end
    end

    # Shorten pwd if prompt is too long
    set -l pwd (prompt_pwd)

    echo -n -s $prompt_host $cwd $pwd $normal $delim
end
