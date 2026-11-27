function fish_prompt.desktop --description 'Write out the desktop-style prompt used over SSH'
    if not set -q __fish_git_prompt_show_informative_status
        set -g __fish_git_prompt_show_informative_status 1
    end

    # Informative status only includes untracked files when this is enabled.
    # The desktop repo sets it as an exported universal variable; the phone
    # repo does not, so set it here for SSH sessions.
    set -g __fish_git_prompt_showuntrackedfiles 1

    if not set -q __fish_git_prompt_color_branch
        set -g __fish_git_prompt_color_branch magenta --bold
    end
    if not set -q __fish_git_prompt_showupstream
        set -g __fish_git_prompt_showupstream informative
    end
    if not set -q __fish_git_prompt_char_upstream_ahead
        set -g __fish_git_prompt_char_upstream_ahead "↑"
    end
    if not set -q __fish_git_prompt_char_upstream_behind
        set -g __fish_git_prompt_char_upstream_behind "↓"
    end
    if not set -q __fish_git_prompt_char_upstream_prefix
        set -g __fish_git_prompt_char_upstream_prefix ""
    end

    if not set -q __fish_git_prompt_char_stagedstate
        set -g __fish_git_prompt_char_stagedstate "●"
    end
    if not set -q __fish_git_prompt_char_dirtystate
        set -g __fish_git_prompt_char_dirtystate "✚"
    end
    if not set -q __fish_git_prompt_char_untrackedfiles
        set -g __fish_git_prompt_char_untrackedfiles "?"
    end
    if not set -q __fish_git_prompt_char_invalidstate
        set -g __fish_git_prompt_char_invalidstate "✖"
    end
    if not set -q __fish_git_prompt_char_cleanstate
        set -g __fish_git_prompt_char_cleanstate "✔"
    end

    if not set -q __fish_git_prompt_color_dirtystate
        set -g __fish_git_prompt_color_dirtystate blue
    end
    if not set -q __fish_git_prompt_color_stagedstate
        set -g __fish_git_prompt_color_stagedstate yellow
    end
    if not set -q __fish_git_prompt_color_invalidstate
        set -g __fish_git_prompt_color_invalidstate red
    end
    if not set -q __fish_git_prompt_color_untrackedfiles
        set -g __fish_git_prompt_color_untrackedfiles $fish_color_normal
    end
    if not set -q __fish_git_prompt_color_cleanstate
        set -g __fish_git_prompt_color_cleanstate green --bold
    end

    set -l color_host $fish_color_host
    if set -q SSH_TTY
        set color_host $fish_color_host_remote
    end

    set -q VIRTUAL_ENV_DISABLE_PROMPT
    or set -g VIRTUAL_ENV_DISABLE_PROMPT true
    set -q VIRTUAL_ENV
    and set -l venv (echo $VIRTUAL_ENV | md5sum | md5sum | string sub -l 4)

    battery.percent.refresh.if.stale
    set -l battery_percentage (battery.percent.cached | string replace '%' '')
    if test -n "$battery_percentage"; and test $battery_percentage -lt 60
        printf '%s ' $battery_percentage
    end

    set_color $color_host
    printf '%s ' (date '+%H%M')

    if set -q venv
        printf '(%s) ' $venv
    else if set -q CONTAINER_ID
        printf '(%s) ' $CONTAINER_ID
    else if set -q COMMAND_PREFIX
        printf '(%s) ' $COMMAND_PREFIX
    end
    set_color normal

    set -l color_cwd $fish_color_cwd
    set -l suffix (random.emoji)
    if string match -qr '^(root|toor)$' -- "$USER"
        if set -q fish_color_cwd_root
            set color_cwd $fish_color_cwd_root
        end
        set suffix '#'
    end

    if string match -q '/net/*' $PWD
        set vcs_prompt ''
    else
        set vcs_prompt (__fish_vcs_prompt)
    end

    # PWD
    set_color $color_cwd
    if test -n "$vcs_prompt"
        printf '%s' (prompt_git_pwd)
    else
        printf '%s' (prompt_pwd)
    end
    set_color normal

    printf '%s ' $vcs_prompt

    echo -n "$suffix "
end
