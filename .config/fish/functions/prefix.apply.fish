function prefix.apply --description 'Apply tracked Termux SSHD overrides'
    set --local root (path resolve (status dirname)/../../..)
    "$root/.termux/prefix/bin/prefix-apply" $argv
end
