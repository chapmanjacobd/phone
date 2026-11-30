function fish_postexec_pipestatus --description 'Print every pipeline status for the postexec hook'
    set -q argv[1]
    or return

    # A single successful command has nothing worth showing.
    if test (count $argv) -eq 1 -a "$argv[1]" -eq 0
        return
    end

    set -l brace_sep_color (set_color $fish_color_status)
    set -l status_color (set_color $fish_color_status)
    set -l separator "$brace_sep_color|$status_color"
    set -l statuses
    for arg in $argv
        if test $arg -gt 128
            set -l signal (fish_status_to_signal $arg)
            if test "$signal" != "$arg"
                set -a statuses "$arg/$signal"
                continue
            end
        end
        set -a statuses $arg
    end
    set -l status_string (string join "$separator" $statuses)
    set -l normal (set_color --reset)

    printf '%s' $normal $brace_sep_color "[" \
        $status_color $status_string \
        $normal $brace_sep_color "]" $normal
end
