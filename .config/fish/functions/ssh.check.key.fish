function ssh.check.key
    set -l key $argv[1]
    set -l target $argv[2..]

    # Resolve the real connection settings (port, user, proxy, known_hosts)
    # but drop IdentityFile entries so only the key below can authenticate.
    set -l cfg (mktemp)
    ssh -G $target 2>/dev/null | rg -v '^identityfile ' >$cfg

    set -l opts -F $cfg \
        -o ControlMaster=no -o ControlPath=none \
        -o IdentityAgent=none -o IdentitiesOnly=yes \
        -o PreferredAuthentications=publickey \
        -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no -o HostbasedAuthentication=no

    ssh $opts -vvv -i $key $target true &| rg 'Authenticated to .* using "publickey"'
    set -l rc $pipestatus[1]

    # Negative test: without a key, authentication must fail.
    ssh $opts -vvv -i /dev/null $target true &| rg -q 'Authenticated to .* using "publickey"'
    and echo '!!!!! WARNING: ssh.check.key NEGATIVE TEST FAILED: authenticated without a key !!!!!' >&2

    rm -f $cfg
    return $rc
end
