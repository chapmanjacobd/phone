function ssh.hostkey.check --description 'Compare the host keys a server offers with known_hosts'
    argparse --name=ssh.hostkey.check 'h/help' 'e/expect=' -- $argv
    or return 2
    if set -q _flag_help
        echo 'usage: ssh.hostkey.check [--expect SHA256:...] [user@]host[:port]'
        echo
        echo 'Shows the keys the server offers and the keys trusted in known_hosts.'
        echo 'It does not connect or authenticate, so it cannot be fooled into'
        echo 'accepting a key the way a login can.'
        echo
        echo 'Exit status: 0 when a trusted key is offered, 1 when the host is new'
        echo 'or changed, 2 when the server could not be checked.'
        return 0
    end
    if test (count $argv) -ne 1
        echo 'usage: ssh.hostkey.check [--expect SHA256:...] [user@]host[:port]' >&2
        return 2
    end

    set -l target $argv[1]
    set -l info (__ssh.hostkey.resolve $target)
    if test $status -ne 0
        echo "ssh.hostkey.check: could not resolve $target" >&2
        return 2
    end
    set -l host $info[1]
    set -l port $info[2]
    set -l lookup_base $info[3]
    set -l alias_flag $info[4]
    set -l knownfiles $info[5..-1]

    # ssh falls back to a plain host entry even on a non-standard port, so
    # look for both forms.
    set -l lookups $lookup_base
    if test "$alias_flag" = 0; and test "$port" != 22
        set -a lookups "[$lookup_base]:$port"
    end

    set -l tmpdir (mktemp -d)
    set -l known_file $tmpdir/known
    touch $known_file
    for file in $knownfiles
        test -f $file
        or continue
        for lookup in $lookups
            ssh-keygen -F $lookup -f $file 2>/dev/null | string match -rv '^#' >>$known_file
        end
    end

    set -l scan_file $tmpdir/offered
    ssh-keyscan -T 5 -p $port $host 2>/dev/null | string match -rv '^#' >$scan_file
    set -l scan_rc $pipestatus[1]

    set -l known_fps
    if test -s $known_file
        set known_fps (ssh-keygen -lf $known_file 2>/dev/null)
    end
    set -l offered_fps
    if test -s $scan_file
        set offered_fps (ssh-keygen -lf $scan_file 2>/dev/null)
    end

    echo "host:        $host"
    echo "port:        $port"
    echo "lookup:      "(string join ' or ' $lookups)
    echo "known_hosts: "(string join ' ' $knownfiles)
    echo
    echo 'trusted keys:'
    if test (count $known_fps) -eq 0
        echo '  (none)'
    else
        for line in $known_fps
            echo "  $line"
        end
    end
    echo
    echo 'offered now:'
    if test (count $offered_fps) -eq 0
        echo "  (none; ssh-keyscan exited $scan_rc)"
    else
        for line in $offered_fps
            echo "  $line"
        end
    end
    echo

    if test (count $offered_fps) -eq 0
        echo "ERROR: $host:$port did not offer any host keys." >&2
        rm -rf $tmpdir
        return 2
    end

    set -l known_values
    for line in $known_fps
        set -a known_values (string match -r 'SHA256:[^ ]+' -- $line)
    end
    set -l offered_values
    for line in $offered_fps
        set -a offered_values (string match -r 'SHA256:[^ ]+' -- $line)
    end

    set -l n_offered (count $offered_values)
    set -l matched 0
    for fingerprint in $offered_values
        if contains -- $fingerprint $known_values
            set matched (math $matched + 1)
        end
    end

    set -l rc 0
    if set -q _flag_expect
        set -l expected $_flag_expect
        if string match -qi 'sha256:*' -- $expected
            set expected "SHA256:"(string sub -s 8 -- $expected)
        else
            set expected "SHA256:$expected"
        end
        if contains -- $expected $offered_values
            echo "EXPECTED: $expected is offered by the server."
            if test $matched -eq 0
                echo "STALE: known_hosts has no matching key. Run: ssh.hostkey.forget $target"
            end
        else
            echo "MISMATCH: $expected is NOT offered by the server." >&2
            set rc 1
        end
    else if test (count $known_fps) -eq 0
        echo "NEW: no key for $host is trusted in known_hosts."
        echo 'Verify a fingerprint above out of band (console, installer, or deploy log) before accepting it.'
        set rc 1
    else if test $matched -eq $n_offered
        echo 'MATCH: every key the server offers is already trusted.'
    else if test $matched -gt 0
        echo "MATCH (partial): $matched of $n_offered offered keys are trusted."
        echo 'ssh will use a matching key type, so the host identity is still verified.'
    else
        echo "CHANGED: none of the offered keys matches known_hosts."
        echo 'If this host was reimaged, verify a fingerprint above out of band, then run:'
        echo "  ssh.hostkey.forget $target"
        set rc 1
    end

    rm -rf $tmpdir
    return $rc
end
