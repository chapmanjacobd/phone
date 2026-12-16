function sandbox.net --description 'Run a command with network, writable CWD, and a temporary home'
    argparse --ignore-unknown all-env -- $argv
    or return
    set -l sandbox_forward_all_env false
    if set -q _flag_all_env
        set sandbox_forward_all_env true
    end

    set -l workdir (command realpath -e -- "$PWD")
    if test $status -ne 0
        printf 'sandbox.net: current directory does not exist: %s\n' "$PWD" >&2
        return 1
    end

    set -l sandbox_command
    if set -q argv[1]; and test -n "$argv[1]"; and not string match -q -- '-*' "$argv[1]"
        set sandbox_command (command basename -- "$argv[1]")
        if not string match -qr '^[A-Za-z0-9_][A-Za-z0-9._+-]*$' -- "$sandbox_command"
            set sandbox_command
        end
    end
    set -l sandbox_is_wine_command false
    if string match -q 'wine*' -- "$sandbox_command"; or test "$sandbox_command" = winetricks
        set sandbox_is_wine_command true
    end

    set -l sandbox_mounts
    # Keep one host Wine prefix available at the sandbox's normal prefix path.
    set -l wine_prefix_host
    set -l wine_prefix_requested false
    if set -q WINEPREFIX[1]; and test -n "$WINEPREFIX[1]"
        set wine_prefix_host $WINEPREFIX[1]
        set wine_prefix_requested true
    else if test "$sandbox_is_wine_command" = true; and test -d "$HOME/.wine"
        set wine_prefix_host "$HOME/.wine"
    end
    set -l wine_prefix_mount /home/sandbox/.wine
    if test -n "$wine_prefix_host"
        set wine_prefix_host (command realpath -e -- "$wine_prefix_host")
        if test $status -ne 0; or not test -d "$wine_prefix_host"
            if test "$wine_prefix_requested" = true
                printf 'sandbox.net: WINEPREFIX does not exist or is not a directory: %s\n' "$WINEPREFIX" >&2
                return 1
            end
            set wine_prefix_host
        else
            set --append sandbox_mounts --bind "$wine_prefix_host" "$wine_prefix_mount"
        end
    end

    set -l sandbox_shell /bin/sh
    if set -q SHELL[1]
        set sandbox_shell $SHELL[1]
    end

    set -l sandbox_term xterm-256color
    if set -q TERM[1]; and test -n "$TERM[1]"
        set sandbox_term $TERM[1]
    end

    if test -d "$HOME/.config"
        set --append sandbox_mounts --bind "$HOME/.config" /home/sandbox/.config
    end
    if test -d "$HOME/bin"
        set --append sandbox_mounts --bind "$HOME/bin" /home/sandbox/bin
    end
    if test -d "$HOME/.local/bin"
        set --append sandbox_mounts --ro-bind "$HOME/.local/bin" /home/sandbox/.local/bin
    end
    if test -d "$HOME/.github"
        set --append sandbox_mounts --bind "$HOME/.github" /home/sandbox/.github
    end
    if test -d "$HOME/j"
        set --append sandbox_mounts --ro-bind "$HOME/j" /home/sandbox/j
    end

    if test -n "$sandbox_command"
        set -l sandbox_state_apps $sandbox_command
        if test "$sandbox_command" = opencode
            # OpenCode's browse MCP server shares relay state with the host browser.
            set --append sandbox_state_apps browse
        end
        for sandbox_app in $sandbox_state_apps
            for sandbox_xdg_dir in .local/share .local/state .cache
                if test -d "$HOME/$sandbox_xdg_dir/$sandbox_app"
                    set --append sandbox_mounts \
                        --bind "$HOME/$sandbox_xdg_dir/$sandbox_app" \
                        "/home/sandbox/$sandbox_xdg_dir/$sandbox_app"
                end
            end
        end
    end

    set -l sandbox_cwd /work
    set -l home_dir (command realpath -e -- "$HOME")
    if test $status -ne 0
        printf 'sandbox.net: home directory does not exist: %s\n' "$HOME" >&2
        return 1
    end
    # Keep host absolute paths (e.g. /home/xk in agent configs) working inside.
    if string match -q '/home/*' -- "$home_dir"; and test "$home_dir" != /home/sandbox
        set --append sandbox_mounts --symlink /home/sandbox "$home_dir"
    end
    if test "$workdir" = "$home_dir"
        set sandbox_cwd /home/sandbox
    else if test "$workdir" = /
        set sandbox_cwd /
    else
        set --append sandbox_mounts --bind "$workdir" /work
    end

    # Forward selected client settings by default; --all-env restores the full export.
    set -l sandbox_env
    for sandbox_env_entry in (command env)
        set -l sandbox_env_parts (string split -m 1 = -- "$sandbox_env_entry")
        if test (count $sandbox_env_parts) -ne 2
            continue
        end
        set -l sandbox_env_name $sandbox_env_parts[1]
        switch $sandbox_env_name
            case HOME PATH SHELL TERM PWD OLDPWD
                continue
            case WINEPREFIX
                if test -n "$wine_prefix_host"
                    set --append sandbox_env --setenv WINEPREFIX "$wine_prefix_mount"
                end
                continue
            case 'LD_*'
                continue
        end
        if test "$sandbox_forward_all_env" = false
            switch $sandbox_env_name
                case 'COPILOT_*' 'CODEX_*' 'GEMINI_*' 'OPENCODE_*'
                case GH_TOKEN GITHUB_TOKEN GH_ENTERPRISE_TOKEN GITHUB_ENTERPRISE_TOKEN GH_HOST GITHUB_HOST
                case 'OPENAI_*' 'ANTHROPIC_*' 'GOOGLE_*' 'AZURE_OPENAI_*'
                case 'MISTRAL_*' 'DEEPSEEK_*' 'COHERE_*' 'TOGETHER_*' 'PERPLEXITY_*' 'XAI_*'
                case 'HF_*' 'OLLAMA_*' 'AWS_*'
                case LANG LANGUAGE 'LC_*' NO_COLOR
                case XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME
                case '*'
                    continue
            end
        end
        set -l sandbox_env_value $sandbox_env_parts[2]
        if test "$sandbox_env_value" = "$HOME"
            set sandbox_env_value /home/sandbox
        else if string match -q -- "$HOME/"'*' "$sandbox_env_value"
            set sandbox_env_value /home/sandbox/(string replace -- "$HOME/" '' "$sandbox_env_value")
        end
        set --append sandbox_env --setenv "$sandbox_env_name" "$sandbox_env_value"
    end

    command bwrap \
        --unshare-all --share-net --new-session --die-with-parent \
        --cap-drop ALL --clearenv \
        --ro-bind /usr /usr \
        --ro-bind /bin /bin \
        --ro-bind /lib /lib \
        --ro-bind-try /lib64 /lib64 \
        --ro-bind-try /opt /opt \
        --ro-bind-try /run/systemd/resolve /run/systemd/resolve \
        --ro-bind-try /etc/ld.so.cache /etc/ld.so.cache \
        --ro-bind-try /etc/alternatives /etc/alternatives \
        --ro-bind /etc/resolv.conf /etc/resolv.conf \
        --ro-bind /etc/hosts /etc/hosts \
        --ro-bind /etc/nsswitch.conf /etc/nsswitch.conf \
        --ro-bind /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt \
        --setenv SSL_CERT_FILE /etc/ssl/certs/ca-certificates.crt \
        --setenv CURL_CA_BUNDLE /etc/ssl/certs/ca-certificates.crt \
        --proc /proc --dev /dev --tmpfs /tmp \
        --dir /home/sandbox \
        --dir /home/sandbox/.local \
        --dir /home/sandbox/.local/share \
        --dir /home/sandbox/.local/state \
        --dir /home/sandbox/.cache \
        --setenv HOME /home/sandbox \
        --setenv SHELL "$sandbox_shell" \
        --setenv TERM "$sandbox_term" \
        --setenv PATH /home/sandbox/bin:/home/sandbox/.local/bin:/usr/local/bin:/usr/bin:/bin \
        $sandbox_env \
        $sandbox_mounts \
        --chdir "$sandbox_cwd" \
        -- $argv
    set -l sandbox_status $status
    return $sandbox_status
end
