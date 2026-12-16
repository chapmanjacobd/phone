function sandbox.net.cwd --description 'Run a command with network, writable CWD, and a temporary home'
    set -l workdir (command realpath -e -- "$PWD")
    if test $status -ne 0
        printf 'sandbox.net.cwd: current directory does not exist: %s\n' "$PWD" >&2
        return 1
    end

    set -l sandbox_shell /bin/sh
    if set -q SHELL[1]
        set sandbox_shell $SHELL[1]
    end

    set -l sandbox_term xterm-256color
    if set -q TERM[1]; and test -n "$TERM[1]"
        set sandbox_term $TERM[1]
    end

    set -l sandbox_mounts
    set -l fish_config_mask
    if test -d "$HOME/.config"
        set --append sandbox_mounts --bind "$HOME/.config" /home/sandbox/.config
        if test -f "$HOME/.config/fish/config.fish"
            set fish_config_mask (command mktemp --tmpdir sandbox.net.cwd.config.XXXXXX)
            if test $status -ne 0
                printf 'sandbox.net.cwd: could not create a Fish config mask\n' >&2
                return 1
            end
            set --append sandbox_mounts --ro-bind "$fish_config_mask" /home/sandbox/.config/fish/config.fish
        end
        if test -d "$HOME/.config/fish/conf.d"
            set --append sandbox_mounts --tmpfs /home/sandbox/.config/fish/conf.d
        end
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

    set -l sandbox_command
    if set -q argv[1]; and test -n "$argv[1]"; and not string match -q -- '-*' "$argv[1]"
        set sandbox_command (command basename -- "$argv[1]")
        if not string match -qr '^[A-Za-z0-9_][A-Za-z0-9._+-]*$' -- "$sandbox_command"
            set sandbox_command
        end
    end
    if test -n "$sandbox_command"
        for sandbox_xdg_dir in .local/share .local/state .cache
            if test -d "$HOME/$sandbox_xdg_dir/$sandbox_command"
                set --append sandbox_mounts \
                    --bind "$HOME/$sandbox_xdg_dir/$sandbox_command" \
                    "/home/sandbox/$sandbox_xdg_dir/$sandbox_command"
            end
        end
    end

    set -l sandbox_cwd /work
    set -l home_dir (command realpath -e -- "$HOME")
    if test $status -ne 0
        printf 'sandbox.net.cwd: home directory does not exist: %s\n' "$HOME" >&2
        if test -n "$fish_config_mask"
            command rm -f -- "$fish_config_mask"
        end
        return 1
    end
    if test "$workdir" = "$home_dir"
        set sandbox_cwd /home/sandbox
    else if test "$workdir" = /
        set sandbox_cwd /
    else
        set --append sandbox_mounts --bind "$workdir" /work
    end

    # Preserve exported credentials and client settings while translating host-home paths.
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
            case 'LD_*'
                continue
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
    if test -n "$fish_config_mask"
        command rm -f -- "$fish_config_mask"
    end
    return $sandbox_status
end
