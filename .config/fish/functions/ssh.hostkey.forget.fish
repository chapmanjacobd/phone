function ssh.hostkey.forget --description 'Remove a host from known_hosts'
    argparse --name=ssh.hostkey.forget 'h/help' 'n/dry-run' -- $argv
    or return 2
    if set -q _flag_help
        echo 'usage: ssh.hostkey.forget [--dry-run] [user@]host[:port] ...'
        echo
        echo 'Removes the known_hosts entry for each target, including entries for'
        echo 'both the plain host and a non-standard port. A timestamped backup is'
        echo 'written next to known_hosts before the first removal.'
        return 0
    end
    if test (count $argv) -lt 1
        echo 'usage: ssh.hostkey.forget [--dry-run] [user@]host[:port] ...' >&2
        return 2
    end

    set -l rc 0
    set -l backed_up
    for target in $argv
        set -l info (__ssh.hostkey.resolve $target)
        if test $status -ne 0
            echo "ssh.hostkey.forget: could not resolve $target" >&2
            set rc 2
            continue
        end
        set -l host $info[1]
        set -l port $info[2]
        set -l lookup_base $info[3]
        set -l alias_flag $info[4]
        set -l knownfiles $info[5..-1]

        set -l lookups $lookup_base
        if test "$alias_flag" = 0; and test "$port" != 22
            set -a lookups "[$lookup_base]:$port"
        end

        set -l found_any 0
        for file in $knownfiles
            test -f $file
            or continue
            for lookup in $lookups
                set -l found (ssh-keygen -F $lookup -f $file 2>/dev/null | string match -rv '^#')
                if not set -q found[1]
                    continue
                end
                set found_any 1
                if set -q _flag_dry_run
                    echo "would remove $lookup from $file:"
                    for line in $found
                        echo "  $line"
                    end
                else
                    if not contains -- $file $backed_up
                        set -l backup "$file.bak-"(date -u +%Y%m%dT%H%M%SZ)
                        command cp -p $file $backup
                        or set rc 1
                        set -a backed_up $file
                    end
                    echo "removing $lookup from $file"
                    ssh-keygen -R $lookup -f $file
                    or set rc 1
                end
            end
        end
        if test $found_any -eq 0
            echo "no known_hosts entry for $target ($host:$port)"
        end
    end
    return $rc
end
