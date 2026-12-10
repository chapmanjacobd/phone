# Pick installed Android packages with fzf and run a command once per package.
#
# rish (Shizuku) runs as Android's shell user, which cannot read Termux's
# private app directory, so fzf stays in Termux and only pm/am commands go
# through rish. From another machine use --ssh HOST: the selection still runs
# locally, but each package command is sent to the phone over SSH.
#
#   apk.select am set-standby-bucket {} restricted
#   apk.select --third-party -- am force-stop {}
#   apk.select --exclude-from tasker/app-wake-lock-allowlist.txt -- am force-stop {}
#   apk.select --ssh phone -- pm clear {}
#   apk.select --dry-run -- cmd package compile -m speed {}
function apk.select --description 'Select Android packages with fzf and run a command for each'
    argparse -n apk.select \
        't/third-party' \
        's/system' \
        'd/disabled' \
        'e/enabled' \
        'u/user=' \
        'H/ssh=' \
        'x/exclude-from=+' \
        'X/exclude=+' \
        'n/dry-run' \
        'h/help' \
        -- $argv
    or return 2

    if set -q _flag_help
        printf '%s\n' \
            'usage: apk.select [OPTIONS] -- COMMAND [ARG ...]' \
            '' \
            'Select installed packages with fzf (tab marks, ctrl-a toggles all)' \
            'and run COMMAND once per package. Use {} for the package name;' \
            'without {} the package is appended to COMMAND.' \
            '' \
            'Options:' \
            '  -t, --third-party       only non-system packages (pm -3)' \
            '  -s, --system            only system packages (pm -s)' \
            '  -d, --disabled          only disabled packages (pm -d)' \
            '  -e, --enabled           only enabled packages (pm -e)' \
            '  -u, --user USER         packages installed for USER (pm --user)' \
            '  -H, --ssh HOST          run rish on HOST instead of locally' \
            '  -x, --exclude-from FILE exclude packages listed in FILE (repeatable)' \
            '  -X, --exclude PACKAGE   exclude PACKAGE (repeatable)' \
            '  -n, --dry-run           print each command instead of running it' \
            '  -h, --help              show this help'
        return 0
    end

    if set -q _flag_system; and set -q _flag_third_party
        echo 'apk.select: --system and --third-party are mutually exclusive' >&2
        return 2
    end
    if set -q _flag_disabled; and set -q _flag_enabled
        echo 'apk.select: --disabled and --enabled are mutually exclusive' >&2
        return 2
    end

    set -l template $argv
    if test (count $template) -eq 0
        echo 'apk.select: missing command (use -- COMMAND ...)' >&2
        return 2
    end

    # Keep the placeholder a whole argument so the quoting stays predictable.
    set -l has_placeholder 0
    for arg in $template
        if test "$arg" = '{}'
            set has_placeholder 1
        else if string match --quiet -- '*{}*' -- $arg
            echo 'apk.select: {} must be a whole argument, e.g. ... {} ...' >&2
            return 2
        end
    end

    set -l host
    if set -q _flag_ssh
        set host $_flag_ssh
    else if not command -q rish
        echo 'apk.select: rish not found; install Shizuku, or pass --ssh HOST' >&2
        return 1
    end

    set -l pm pm list packages
    set -q _flag_user; and set -a pm --user $_flag_user
    set -q _flag_system; and set -a pm -s
    set -q _flag_third_party; and set -a pm -3
    set -q _flag_disabled; and set -a pm -d
    set -q _flag_enabled; and set -a pm -e

    set -l pm_script (string join -- ' ' $pm)
    # rish may forward remote output to either stdout or stderr, so merge both
    # and keep only the package lines.
    set -l raw_packages
    if test -n "$host"
        set raw_packages (ssh $host (string join -- ' ' (__apk_select_quote rish -c $pm_script)) 2>&1)
    else
        set raw_packages (command rish -c $pm_script 2>&1)
    end
    set -l list_status $status
    set -l packages (printf '%s\n' $raw_packages | string match --regex '^package:.*' | string sub --start 9)
    if test $list_status -ne 0
        echo "apk.select: could not list packages (status $list_status)" >&2
        printf '%s\n' $raw_packages | string match --invert --regex '^package:' | string match --invert --regex '^$' >&2
        return 1
    end

    set -l excluded $_flag_exclude
    for file in $_flag_exclude_from
        if not test -r $file
            echo "apk.select: cannot read exclude file: $file" >&2
            return 1
        end
        for line in (command cat -- $file)
            set -l package (string replace --regex '[[:space:]]+#.*$' '' -- (string trim -- $line))
            if test -z "$package"; or string match --quiet --regex '^#' -- $package
                continue
            end
            set -a excluded $package
        end
    end
    if set -q excluded[1]
        set -l filtered
        for package in $packages
            contains -- $package $excluded; or set -a filtered $package
        end
        set packages $filtered
    end

    if test (count $packages) -eq 0
        echo 'apk.select: no packages matched the filters' >&2
        printf '%s\n' $raw_packages | string match --invert --regex '^package:' | string match --invert --regex '^$' >&2
        return 1
    end

    set -l selected (printf '%s\n' $packages | _fzf_wrapper \
        --multi \
        --prompt='app> ' \
        --header='tab mark · ctrl-a all · enter run')
    set -l fzf_status $status
    if test $fzf_status -ne 0
        return $fzf_status
    end
    if test (count $selected) -eq 0
        return 0
    end

    set -l script_parts
    for arg in $template
        if test "$arg" = '{}'
            set -a script_parts '"$1"'
        else
            set -a script_parts (__apk_select_quote $arg)
        end
    end
    if test $has_placeholder -eq 0
        set -a script_parts '"$1"'
    end
    set -l script (string join -- ' ' $script_parts)

    set -l failures 0
    for package in $selected
        if test -n "$host"
            set -l remote (string join -- ' ' (__apk_select_quote rish -c $script apk.select $package))
            if set -q _flag_dry_run
                printf 'ssh %s %s\n' (__apk_select_quote $host) $remote
                continue
            end
            ssh $host $remote
        else
            if set -q _flag_dry_run
                printf 'rish -c %s apk.select %s\n' (__apk_select_quote $script) (__apk_select_quote $package)
                continue
            end
            command rish -c $script apk.select $package
        end
        or set failures (math $failures + 1)
    end

    if test $failures -gt 0
        echo "apk.select: $failures command(s) failed to run" >&2
        return 1
    end
end

function __apk_select_quote --description 'Quote each argument for a POSIX shell'
    for arg in $argv
        if string match --quiet --regex -- '^[A-Za-z0-9_./:@%+,-]+$' $arg
            printf '%s\n' $arg
        else
            printf "'%s'\n" (string replace --all -- "'" "'\\''" $arg)
        end
    end
end
