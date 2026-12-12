# Tests for ssh.hostkey.check and ssh.hostkey.forget.
# Run with: fishtape ~/.config/fish/tests/ssh.hostkey.fish

set -g tmp (mktemp -d)
set -g test_host 192.168.1.50
set -g test_realhost 192.168.1.50
set -g test_port 22
set -g test_known $tmp/known_hosts
set -g test_scan $tmp/scan
set -g test_authorized $tmp/authorized_keys

function ssh
    if contains -- -G $argv
        echo "user xk"
        echo "hostname $test_realhost"
        echo "port $test_port"
        echo "userknownhostsfile $test_known"
    else
        command ssh $argv
    end
end

function ssh-keyscan
    cat $test_scan
end

function write_known --argument-names host keyfile
    set -l pub (cat $keyfile.pub)
    printf '%s %s\n' $host "$pub" >$test_known
end

function write_scan --argument-names host keyfile
    set -l pub (cat $keyfile.pub)
    printf '%s %s\n' $host "$pub" >$test_scan
end

ssh-keygen -q -t ed25519 -N '' -f $tmp/old_ed25519
ssh-keygen -q -t rsa -b 2048 -N '' -f $tmp/new_rsa

set -g old_fp (ssh-keygen -lf $tmp/old_ed25519.pub | string split ' ')[2]
set -g new_fp (ssh-keygen -lf $tmp/new_rsa.pub | string split ' ')[2]

# A key the server offers that is already trusted.
write_known $test_host $tmp/old_ed25519
write_scan $test_host $tmp/old_ed25519

@test "check accepts a matching key" (ssh.hostkey.check $test_host >/dev/null 2>&1; echo $status) = 0
@test "check reports MATCH for a matching key" (ssh.hostkey.check $test_host | string match -q '*MATCH:*'; echo $status) = 0

# A key the server offers that differs from the trusted key.
write_known $test_host $tmp/old_ed25519
write_scan $test_host $tmp/new_rsa

@test "check rejects a changed key" (ssh.hostkey.check $test_host >/dev/null 2>&1; echo $status) = 1
@test "check reports CHANGED for a changed key" (ssh.hostkey.check $test_host | string match -q '*CHANGED:*'; echo $status) = 0
@test "check shows the old fingerprint" (ssh.hostkey.check $test_host | string match -q "*$old_fp*"; echo $status) = 0
@test "check shows the new fingerprint" (ssh.hostkey.check $test_host | string match -q "*$new_fp*"; echo $status) = 0

# A fingerprint supplied out of band.
write_known $test_host $tmp/old_ed25519
write_scan $test_host $tmp/new_rsa

@test "check accepts the expected fingerprint" (ssh.hostkey.check --expect $new_fp $test_host >/dev/null 2>&1; echo $status) = 0
@test "check warns that known_hosts is stale" (ssh.hostkey.check --expect $new_fp $test_host | string match -q '*STALE:*'; echo $status) = 0
@test "check rejects a wrong expected fingerprint" (ssh.hostkey.check --expect $old_fp $test_host >/dev/null 2>&1; echo $status) = 1

# No entry at all.
: >$test_known
write_scan $test_host $tmp/new_rsa

@test "check reports a new host" (ssh.hostkey.check $test_host >/dev/null 2>&1; echo $status) = 1
@test "check says NEW for a new host" (ssh.hostkey.check $test_host | string match -q '*NEW:*'; echo $status) = 0

# Non-standard port, where ssh checks both [host]:port and host.
set test_port 2222
set -l pub (cat $tmp/new_rsa.pub)
printf '[%s]:%s %s\n' $test_host $test_port "$pub" >$test_known
write_scan $test_host $tmp/new_rsa

@test "check finds a bracket host:port entry" (ssh.hostkey.check $test_host:$test_port >/dev/null 2>&1; echo $status) = 0

# forget removes both forms for the target and leaves other hosts alone.
set test_port 2222
set -l pub (cat $tmp/old_ed25519.pub)
printf '%s %s\n' $test_host "$pub" >$test_known
printf '[%s]:%s %s\n' $test_host $test_port "$pub" >>$test_known
printf 'other.example %s\n' "$pub" >>$test_known
set -l before_file $tmp/before
cat $test_known >$before_file

ssh.hostkey.forget $test_host:$test_port >/dev/null

@test "forget removes the plain host entry" (string match -q "*$test_host *" <$test_known; echo $status) = 1
@test "forget removes the bracket host:port entry" (string match -q "*[$test_host]:$test_port *" <$test_known; echo $status) = 1
@test "forget keeps other hosts" (string match -q '*other.example *' <$test_known; echo $status) = 0
set -l backup (command ls $tmp/known_hosts.bak-* 2>/dev/null)[1]
@test "forget writes a timestamped backup" (test -n "$backup"; echo $status) = 0
@test "the backup preserves the original file" (diff -q $before_file $backup >/dev/null; echo $status) = 0

# Dry run must not touch the file.
set -l before (cat $test_known)
ssh.hostkey.forget --dry-run $test_host:$test_port >/dev/null
@test "dry run leaves known_hosts unchanged" (string match -q "$before" <$test_known; echo $status) = 0

# A Host alias stores keys under its resolved HostName, not under the alias.
set test_realhost 10.20.30.40
set test_port 22
write_known $test_realhost $tmp/old_ed25519
write_scan $test_realhost $tmp/old_ed25519

@test "check finds an alias's keys under the resolved hostname" (ssh.hostkey.check myalias >/dev/null 2>&1; echo $status) = 0

write_known $test_realhost $tmp/old_ed25519
ssh.hostkey.forget myalias >/dev/null

@test "forget finds an alias's entry under the resolved hostname" (string match -q "*$test_realhost *" <$test_known; echo $status) = 1

: >$test_known
set -l message (ssh.hostkey.forget myalias)

@test "forget reports the resolved host it looked up" (string match -q "*$test_realhost*" -- $message; echo $status) = 0
@test "forget does not add :22 to a default-port lookup" (string match -q "*$test_realhost:22*" -- $message; echo $status) = 1

# Cleanup.
rm -rf $tmp
