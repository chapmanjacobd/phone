function ssh.check.key
    ssh -F /dev/null \
          -o ControlMaster=no -o ControlPath=none \
          -o IdentityAgent=none -o IdentitiesOnly=yes \
          -o PreferredAuthentications=publickey \
          -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no -o HostbasedAuthentication=no \
          -vvv -i $argv true &| rg 'Server accepts key'
    set -l rc $status

    # Negative test: the server must not accept a key from /dev/null.
    ssh -F /dev/null \
          -o ControlMaster=no -o ControlPath=none \
          -o IdentityAgent=none -o IdentitiesOnly=yes \
          -o PreferredAuthentications=publickey \
          -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no -o HostbasedAuthentication=no \
          -vvv -i /dev/null $argv[2..] true &| rg -q 'Server accepts key'
    and echo '!!!!! WARNING: ssh.check.key NEGATIVE TEST FAILED: server accepted a key from /dev/null !!!!!' >&2

    return $rc
end
