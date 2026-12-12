function __ssh.hostkey.resolve --description 'Resolve an ssh target for known_hosts work'
    set -l target $argv[1]
    if test -z "$target"
        return 1
    end

    set -l user
    set -l hostport $target
    if string match -q '*@*' -- $hostport
        set -l parts (string split -r -m1 @ -- $hostport)
        set user $parts[1]
        set hostport $parts[2]
    end

    set -l host $hostport
    set -l port
    if string match -qr '^\[[^]]+\](:[0-9]+)?$' -- $hostport
        set -l parts (string match -r '^\[([^]]+)\](?::([0-9]+))?$' -- $hostport)
        set host $parts[2]
        if set -q parts[3]
            set port $parts[3]
        end
    else if string match -qr '^[^:]+:[0-9]+$' -- $hostport
        set -l parts (string split -m1 : -- $hostport)
        set host $parts[1]
        set port $parts[2]
    end

    test -n "$host"
    or return 1

    # Let ssh apply the Host blocks, then use its effective hostname and port
    # for ssh-keyscan. ssh records known_hosts entries under that resolved
    # hostname, not under the alias as typed, unless HostKeyAlias overrides it.
    set -l ssh_target $host
    if test -n "$user"
        set ssh_target $user@$host
    end
    set -l gargs -G
    if test -n "$port"
        set -a gargs -p $port
    end
    set -a gargs $ssh_target

    set -l config (ssh $gargs 2>/dev/null)
    set -l realhost $host
    set -l realport $port
    set -l hostkeyalias
    set -l knownfiles
    for line in $config
        set -l match (string match -r '^(\S+)[ \t]+(.*)$' -- $line)
        test (count $match) -ge 3
        or continue
        switch $match[2]
            case hostname
                set realhost $match[3]
            case port
                set realport $match[3]
            case hostkeyalias
                set hostkeyalias $match[3]
            case userknownhostsfile
                set knownfiles (string split -n ' ' -- $match[3])
        end
    end

    test -n "$realhost"
    or set realhost $host
    test -n "$realport"
    or set realport 22
    if not set -q knownfiles[1]
        set knownfiles $HOME/.ssh/known_hosts
    end

    set -l lookup $realhost
    set -l alias_flag 0
    if test -n "$hostkeyalias"
        set lookup $hostkeyalias
        set alias_flag 1
    end

    printf '%s\n' $realhost $realport $lookup $alias_flag $knownfiles
end
