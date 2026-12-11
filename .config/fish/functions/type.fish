# Describe commands with cmd.info on an interactive terminal.
function type --description 'Describe a command (cmd.info for files and abbreviations)'
    # Command substitution captures stdout, so only decorate terminal output.
    if not status --is-interactive; or not isatty stdout
        builtin type $argv
        return
    end
    if not set -q argv[1]
        builtin type $argv
        return
    end
    # cmd.info-only flags that builtin type does not understand.
    if contains -- $argv[1] --full --no-version --no-source --no-package --no-color --which --all --verbose
        cmd.info $argv
        return
    end
    if string match -qr '^-' -- $argv[1]
        builtin type $argv
        return
    end
    # Keep fish's native output for functions, builtins, keywords, and
    # missing names; only replace it when every argument is a file on PATH or
    # an abbreviation. Abbreviations win over files because typing the word
    # in an interactive shell expands the abbreviation.
    set -l has_abbreviation 0
    for arg in $argv
        set -l kind (builtin type -t -- $arg 2>/dev/null)
        if test "$kind" = file
            if abbr --query -- $arg 2>/dev/null
                set has_abbreviation 1
            end
            continue
        end
        if test -z "$kind"; and abbr --query -- $arg 2>/dev/null
            set has_abbreviation 1
            continue
        end
        builtin type $argv
        return
    end
    # Abbreviations are shell state, so cmd.info must not restrict itself to PATH.
    if test $has_abbreviation = 1
        cmd.info $argv
    else
        cmd.info --which $argv
    end
end
