# Run one prompt per item through an agent command.
#
# The interface is deliberately close to GNU parallel:
#
#     run.each <prompt> -- <agent command...> ::: <item>...
#
# Options come first, the prompt and agent command follow, and everything
# after ::: is an item. Each item is appended to the prompt, or replaces {}
# when the prompt contains a placeholder.

function __run_each_usage
    printf '%s\n' \
        'Usage: run.each [options] <prompt> -- <agent command...> ::: <item>...' \
        '' \
        'Run <agent command> once per item, with the item appended to the prompt' \
        'on a new line. If the prompt contains {}, every {} is replaced by the' \
        'item instead.' \
        '' \
        'Interactive OpenCode commands (opencode mini or opencode with no' \
        'subcommand) run through opencode.steer: the prompt is passed with' \
        '--prompt, the session stays interactive so you can steer it, and it' \
        'exits automatically when idle so the next item starts.' \
        '' \
        'Options:' \
        '  -j, --jobs N    Run up to N items at a time (default: 1)' \
        '      --commit    Commit after each successful item, using the item as' \
        '                  the commit message. Requires --jobs 1 and a clean' \
        '                  work tree.' \
        '      --fail-fast Stop after the first failure. Requires --jobs 1.' \
        '  -h, --help      Show this help' \
        '' \
        'Examples:' \
        '  run.each "Summarize this page" -- opencode run --auto ::: https://a https://b' \
        '  run.each "Extract recipes from {}" -- opencode run --auto ::: https://a https://b' \
        '  run.each "Review this file" -- opencode mini ::: a.md b.md' \
        '  run.each -j 3 "Review this file" -- copilot --allow-all ::: a.md b.md c.md'
end

function __run_each_one --argument-names index total has_slot copilot interactive prompt item
    set -l agent_cmd $argv[8..-1]

    set -l expanded $prompt
    if test "$has_slot" = 1
        set expanded (string replace -a -- '{}' $item $prompt | string collect)
    else
        set -l newline '
'
        set expanded "$prompt$newline$item"
    end

    echo "==> [$index/$total] $item"

    set -l code 0
    if test "$interactive" = 1
        opencode.steer $expanded -- $agent_cmd
        set code $status
    else if test "$copilot" = 1
        $agent_cmd -p $expanded
        set code $status
    else
        $agent_cmd $expanded
        set code $status
    end

    if set -q RUN_EACH_STATUS
        printf '%s\n' $code >$RUN_EACH_STATUS
    end

    return $code
end

function run.each --description 'Run a prompt once per item through an agent'
    set -l jobs 1
    set -l do_commit 0
    set -l fail_fast 0

    while test (count $argv) -gt 0
        switch $argv[1]
            case -j --jobs
                set -e argv[1]
                if test (count $argv) -eq 0
                    echo 'run.each: missing value for --jobs (try --help)' >&2
                    return 1
                end
                set jobs $argv[1]
                set -e argv[1]
            case --commit
                set do_commit 1
                set -e argv[1]
            case --fail-fast
                set fail_fast 1
                set -e argv[1]
            case -h --help
                __run_each_usage
                return 0
            case '-*'
                echo "run.each: unknown option: $argv[1] (try --help)" >&2
                return 1
            case '*'
                break
        end
    end

    if not string match -qr '^[0-9]+$' -- $jobs
        echo "run.each: invalid job count: $jobs" >&2
        return 1
    end
    if test $jobs -lt 1
        echo "run.each: job count must be at least 1: $jobs" >&2
        return 1
    end

    set -l agent_sep (contains -i -- '--' $argv)
    if test -z "$agent_sep"
        echo 'run.each: missing -- before the agent command (try --help)' >&2
        return 1
    end

    set -l prompt_parts $argv[1..(math $agent_sep - 1)]
    set -l after_agent_sep $argv[(math $agent_sep + 1)..-1]

    if test (count $prompt_parts) -eq 0
        echo 'run.each: missing prompt before -- (try --help)' >&2
        return 1
    end

    set -l item_sep (contains -i -- ':::' $after_agent_sep)
    if test -z "$item_sep"
        echo 'run.each: missing ::: before the items (try --help)' >&2
        return 1
    end

    set -l agent_cmd $after_agent_sep[1..(math $item_sep - 1)]
    set -l items $after_agent_sep[(math $item_sep + 1)..-1]

    if test (count $agent_cmd) -eq 0
        echo 'run.each: missing agent command after -- (try --help)' >&2
        return 1
    end
    if test (count $items) -eq 0
        echo 'run.each: missing items after ::: (try --help)' >&2
        return 1
    end
    if not command -q -- $agent_cmd[1]
        echo "run.each: agent command not found: $agent_cmd[1]" >&2
        return 1
    end

    set -l prompt (string join ' ' -- $prompt_parts)
    set -l has_slot 0
    if string match -q -- '*{}*' $prompt
        set has_slot 1
    end

    set -l copilot 0
    set -l agent_name (basename -- $agent_cmd[1])
    if test "$agent_name" = copilot
        set copilot 1
    end

    set -l interactive 0
    if test "$agent_name" = opencode
        if test (count $agent_cmd) -eq 1
            set interactive 1
        else if test "$agent_cmd[2]" = mini
            set interactive 1
        else if string match -q -- '-*' "$agent_cmd[2]"
            set interactive 1
        end
    end
    if test "$interactive" = 1
        if test $jobs -ne 1
            echo 'run.each: interactive OpenCode requires --jobs 1' >&2
            return 1
        end
        if not command -q -- opencode.steer
            echo 'run.each: opencode.steer is required for interactive OpenCode sessions' >&2
            return 1
        end
    end

    set -l repo
    if test $do_commit -eq 1
        if test $jobs -ne 1
            echo 'run.each: --commit requires --jobs 1' >&2
            return 1
        end
        if not git rev-parse --is-inside-work-tree >/dev/null 2>&1
            echo 'run.each: --commit requires a git work tree' >&2
            return 1
        end

        set repo (git rev-parse --show-toplevel)
        if not git -C $repo diff --cached --quiet
            echo 'run.each: the git index already has staged changes; commit or unstage them first' >&2
            return 1
        end
        set -l dirty (git -C $repo status --porcelain --untracked-files=normal)
        if test -n "$dirty"
            printf '%s\n' \
                'run.each: --commit requires a clean work tree:' \
                $dirty >&2
            return 1
        end
    end

    if test $fail_fast -eq 1 -a $jobs -ne 1
        echo 'run.each: --fail-fast requires --jobs 1' >&2
        return 1
    end

    set -l total (count $items)
    set -l processed 0
    set -l failures 0
    set -l committed 0

    if test $jobs -eq 1
        for item in $items
            set processed (math $processed + 1)

            __run_each_one $processed $total $has_slot $copilot $interactive $prompt $item $agent_cmd
            set -l code $status

            if test $code -ne 0
                set failures (math $failures + 1)
                echo "!! Agent failed for $item (exit $code)." >&2

                if test $do_commit -eq 1
                    set -l leftover (git -C $repo status --porcelain --untracked-files=normal)
                    if test -n "$leftover"
                        printf '%s\n' \
                            'The failed item left changes in the work tree; stopping so they are not mixed into the next commit:' \
                            $leftover >&2
                        break
                    end
                end

                if test $fail_fast -eq 1
                    echo 'Stopping after the first failure (--fail-fast).' >&2
                    break
                end
                continue
            end

            if test $do_commit -eq 1
                git -C $repo add -A
                if git -C $repo diff --cached --quiet
                    echo "-- No changes after $item; nothing to commit."
                else if git -C $repo commit --message="$item"
                    set committed (math $committed + 1)
                else
                    set failures (math $failures + 1)
                    echo "!! Commit failed for $item; stopping." >&2
                    break
                end
            end
        end
    else
        # Fish cannot background a function directly, so each worker is a child
        # fish process that sources this file and runs one item. Items are
        # processed in batches of at most $jobs.
        set -l self (status filename)
        if not test -f "$self"
            set self $__fish_config_dir/functions/run.each.fish
        end

        set -l tmp (mktemp -d)
        set -l start 1
        while test $start -le $total
            set -l stop (math $start + $jobs - 1)
            if test $stop -gt $total
                set stop $total
            end

            set -l pids
            for i in (seq $start $stop)
                env RUN_EACH_STATUS="$tmp/$i.status" \
                    fish -c 'source $argv[1]; __run_each_one $argv[2..-1]' -- \
                    $self $i $total $has_slot $copilot $interactive $prompt $items[$i] $agent_cmd &
                set -a pids $last_pid
            end

            for pid in $pids
                wait $pid
            end

            for i in (seq $start $stop)
                set processed (math $processed + 1)

                set -l code 1
                if test -f "$tmp/$i.status"
                    set code (cat "$tmp/$i.status")
                end

                if test "$code" -ne 0
                    set failures (math $failures + 1)
                    echo "!! Agent failed for $items[$i] (exit $code)." >&2
                end
            end

            set start (math $stop + 1)
        end
        command rm -rf -- $tmp
    end

    echo
    if test $do_commit -eq 1
        echo "Summary: $processed item(s) processed, $failures failure(s), $committed commit(s)"
    else
        echo "Summary: $processed item(s) processed, $failures failure(s)"
    end

    test $failures -eq 0
end
