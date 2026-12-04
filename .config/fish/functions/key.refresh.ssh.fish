# Defined via `source`
function key.refresh.ssh
    set oldkey (mktemp --tmpdir=(path resolve ~/.ssh/old/) id_rsa_4096_XXXXX)
    mv ~/.ssh/id_rsa_4096 $oldkey
    mv ~/.ssh/id_rsa_4096.pub $oldkey.pub

    ssh-keygen -t rsa -b 4096 -f ~/.ssh/id_rsa_4096 -C (hostname) -q -N '' </dev/zero || true
    cat ~/.ssh/id_rsa_4096.pub >>~/.ssh/authorized_keys
    file.lines.filter ~/.ssh/authorized_keys (cat $oldkey.pub)
    cat ~/.ssh/id_rsa_4096.pub
end
