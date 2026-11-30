function fish_prompt_postexec_body --description 'Print duration and pipestatus after a slow or failed command'
    set -l last_pipestatus $argv

    set -l failed 0
    for s in $last_pipestatus
        if test $s -ne 0
            set failed 1
        end
    end
    if not set -q CMD_DURATION; or test $failed -eq 0 -a $CMD_DURATION -le 300
        return
    end

    set -l pipestatus_string (fish_postexec_pipestatus $last_pipestatus)

    printf (random.block)
    printf (random.block)
    printf (random.block)
    printf (random.block)
    printf ' '

    if set -q CMD_DURATION; and test $CMD_DURATION -gt 300
        printf '%s' (math -s1 $CMD_DURATION / 1000)s
        if test -n "$pipestatus_string"
            printf ' %s' $pipestatus_string
        end
        printf '\n'
        set -e CMD_DURATION
    else
        printf '%s\n' $pipestatus_string
    end
end
