function ssh.check.key
    ssh -F /dev/null \
          -o ControlMaster=no -o ControlPath=none \
          -o IdentityAgent=none -o IdentitiesOnly=yes \                                             -o PreferredAuthentications=publickey \                                                   -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no -o                      HostbasedAuthentication=no \
          -vvv -i $argv true
end
