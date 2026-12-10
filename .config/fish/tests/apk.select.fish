# Tests for apk.select. Run with: fishtape ~/.config/fish/tests/apk.select.fish

set --global apk_select_test_bin (mktemp -d)
set --global apk_select_test_log $apk_select_test_bin/rish.log
set --global --export APK_SELECT_TEST_LOG $apk_select_test_log
set --global --export PATH $apk_select_test_bin $PATH

printf '%s\n' \
    '#!/bin/sh' \
    '{' \
    '    sep=' \
    '    for arg in "$@"; do' \
    '        printf "%s%s" "$sep" "$arg"' \
    '        sep="|"' \
    '    done' \
    '    printf "\n"' \
    '} >>"$APK_SELECT_TEST_LOG"' \
    'if [ "$1" = "-c" ]; then' \
    '    case "$2" in' \
    '        "pm list packages"*)' \
    '            if [ -n "$APK_SELECT_TEST_PM_STDERR" ]; then' \
    '                printf "package:com.example.a\npackage:com.example.b\n" >&2' \
    '            else' \
    '                printf "package:com.example.a\npackage:com.example.b\n"' \
    '            fi' \
    '            ;;' \
    '    esac' \
    'fi' \
    >$apk_select_test_bin/rish
chmod +x $apk_select_test_bin/rish

set --global apk_select_test_selection
set --global apk_select_test_fzf_status 0
set --global apk_select_test_ssh_calls

function ssh
    set --global --append apk_select_test_ssh_calls (string join -- '|' $argv)
    if string match --quiet -- '*pm list packages*' -- $argv[2]
        printf 'package:com.example.a\npackage:com.example.b\n'
    end
end

function fzf
    set -l lines
    while read -l line
        set -a lines $line
    end
    test $apk_select_test_fzf_status -eq 0; or return $apk_select_test_fzf_status
    if set -q apk_select_test_selection[1]
        for line in $lines
            contains -- $line $apk_select_test_selection; and printf '%s\n' $line
        end
    end
end

function apk_select_test_reset
    : >$apk_select_test_log
    set --global apk_select_test_selection 'com.example.a' 'com.example.b'
    set --global apk_select_test_fzf_status 0
    set --global apk_select_test_ssh_calls
    set --erase --global APK_SELECT_TEST_PM_STDERR
end

@test "replaces a whole {} argument" (
    apk_select_test_reset
    apk.select --dry-run -- am set-standby-bucket {} restricted | string join '|'
) = 'rish -c '\''am set-standby-bucket "$1" restricted'\'' apk.select com.example.a|rish -c '\''am set-standby-bucket "$1" restricted'\'' apk.select com.example.b'

@test "appends the package when the command has no {}" (
    apk_select_test_reset
    apk.select --dry-run -- am force-stop | string join '|'
) = 'rish -c '\''am force-stop "$1"'\'' apk.select com.example.a|rish -c '\''am force-stop "$1"'\'' apk.select com.example.b'

@test "quotes command arguments before sending them through rish" (
    apk_select_test_reset
    apk.select -- am force-stop 'name with spaces' >/dev/null
    string join -- '|' (tail -n +2 $apk_select_test_log)
) = '-c|am force-stop '\''name with spaces'\'' "$1"|apk.select|com.example.a|-c|am force-stop '\''name with spaces'\'' "$1"|apk.select|com.example.b'

@test "passes package filters to pm" (
    apk_select_test_reset
    apk.select --dry-run --third-party --user 10 -- am force-stop {} >/dev/null
    sed -n '1p' $apk_select_test_log
) = '-c|pm list packages --user 10 -3'

@test "excludes packages listed in a file" (
    apk_select_test_reset
    set -l exclude_file $apk_select_test_bin/excludes.txt
    printf '# a comment\n\ncom.example.a # inline comment\n' >$exclude_file
    apk.select --dry-run --exclude-from $exclude_file -- am force-stop {} | string join '|'
) = 'rish -c '\''am force-stop "$1"'\'' apk.select com.example.b'

@test "excludes packages given directly" (
    apk_select_test_reset
    apk.select --dry-run --exclude com.example.a -- am force-stop {} | string join '|'
) = 'rish -c '\''am force-stop "$1"'\'' apk.select com.example.b'

@test "rejects an unreadable exclude file" (
    apk_select_test_reset
    apk.select --dry-run --exclude-from /nonexistent/excludes.txt -- am force-stop {} 2>/dev/null
    echo $status
) = 1

@test "reads package lines from rish stderr" (
    apk_select_test_reset
    set --global --export APK_SELECT_TEST_PM_STDERR 1
    apk.select --dry-run -- am force-stop {} | count
) = 2

@test "sends only the selected packages to rish" (
    apk_select_test_reset
    set --global apk_select_test_selection 'com.example.b'
    apk.select --dry-run -- am force-stop {} | count
) = 1

@test "returns fzf's cancellation status without running commands" (
    apk_select_test_reset
    set --global apk_select_test_selection
    set --global apk_select_test_fzf_status 130
    apk.select --dry-run -- am force-stop {}
    echo $status
) = 130

@test "rejects system and third-party together" (
    apk_select_test_reset
    apk.select --system --third-party -- am force-stop 2>/dev/null
    echo $status
) = 2

@test "rejects disabled and enabled together" (
    apk_select_test_reset
    apk.select --disabled --enabled -- am force-stop 2>/dev/null
    echo $status
) = 2

@test "rejects a missing command" (
    apk_select_test_reset
    apk.select --dry-run 2>/dev/null
    echo $status
) = 2

@test "rejects an embedded placeholder" (
    apk_select_test_reset
    apk.select --dry-run -- am force-stop prefix{} 2>/dev/null
    echo $status
) = 2

@test "runs each command through ssh when --ssh is given" (
    apk_select_test_reset
    apk.select --ssh phone -- am force-stop {} >/dev/null
    string join -- '|' $apk_select_test_ssh_calls
) = 'phone|rish -c '\''pm list packages'\''|phone|rish -c '\''am force-stop "$1"'\'' apk.select com.example.a|phone|rish -c '\''am force-stop "$1"'\'' apk.select com.example.b'
