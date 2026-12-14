# Tests for run.each. Run with: fishtape ~/.config/fish/tests/run.each.fish

set -g run_each_test_dir (mktemp -d)
set -g run_each_test_log $run_each_test_dir/calls
set -g run_each_test_repo $run_each_test_dir/repo
set -g run_each_test_count $run_each_test_dir/count
set -g run_each_test_agent $run_each_test_dir/agent
set -g run_each_test_writer $run_each_test_dir/writer
set -g run_each_test_counter $run_each_test_dir/counter
set -g run_each_test_opencode $run_each_test_dir/opencode
set -g run_each_test_steer $run_each_test_dir/opencode.steer
set -g run_each_test_steer_log $run_each_test_dir/steer.log

# Logs the whole prompt, one line per call, with newlines shown as ⏎.
printf '%s\n' \
    '#!/usr/bin/env fish' \
    'set -l prompt $argv[-1]' \
    'string replace -a -- \n "⏎" $prompt >> $RUN_EACH_TEST_LOG' \
    'if string match -q -- "*fail*" $prompt' \
    '    exit 7' \
    'end' \
    'exit 0' >$run_each_test_agent

# Writes the item's prompt into a file named after the item, for commit tests.
printf '%s\n' \
    '#!/usr/bin/env fish' \
    'set -l prompt $argv[-1]' \
    'set -l item (string split \n -- $prompt)[-1]' \
    'printf "%s\n" $prompt > $RUN_EACH_TEST_REPO/$item.txt' >$run_each_test_writer

# Records one marker per invocation, for concurrency tests.
printf '%s\n' \
    '#!/usr/bin/env fish' \
    'printf "x\n" >> $RUN_EACH_TEST_COUNT' >$run_each_test_counter

# Fails if run.each calls the interactive opencode command directly.
printf '%s\n' \
    '#!/usr/bin/env fish' \
    'echo direct >> $RUN_EACH_TEST_STEER_LOG' \
    'exit 9' >$run_each_test_opencode

# Records the prompt and the forwarded agent command for interactive tests.
printf '%s\n' \
    '#!/usr/bin/env fish' \
    'string replace -a -- \n "⏎" $argv[1] >> $RUN_EACH_TEST_STEER_LOG' \
    'printf "\n" >> $RUN_EACH_TEST_STEER_LOG' \
    'string join "|" -- $argv[2..-1] >> $RUN_EACH_TEST_STEER_LOG' \
    'printf "\n" >> $RUN_EACH_TEST_STEER_LOG' >$run_each_test_steer

chmod +x $run_each_test_agent $run_each_test_writer $run_each_test_counter $run_each_test_opencode $run_each_test_steer

mkdir -p $run_each_test_repo
git -C $run_each_test_repo init -q
git -C $run_each_test_repo config user.email run-each@example.com
git -C $run_each_test_repo config user.name 'run.each tests'
git -C $run_each_test_repo commit -q --allow-empty -m init

function run_each_test_run
    set -lx RUN_EACH_TEST_LOG $run_each_test_log
    set -lx RUN_EACH_TEST_REPO $run_each_test_repo
    set -lx RUN_EACH_TEST_COUNT $run_each_test_count
    set -lx RUN_EACH_TEST_STEER_LOG $run_each_test_steer_log
    run.each $argv
end

function run_each_test_reset
    rm -f $run_each_test_log $run_each_test_count $run_each_test_steer_log
end

function run_each_test_calls
    if not test -f $run_each_test_log
        return
    end
    string join '|' (string split \n -- (cat $run_each_test_log))
end

@test "appends each item to the prompt" (
    run_each_test_reset
    run_each_test_run 'do' -- $run_each_test_agent ::: a b >/dev/null
    run_each_test_calls
) = 'do⏎a|do⏎b'

@test "substitutes every {} with the item" (
    run_each_test_reset
    run_each_test_run 'about {} and {}' -- $run_each_test_agent ::: one two >/dev/null
    run_each_test_calls
) = 'about one and one|about two and two'

@test "continues after a failure by default" (
    run_each_test_reset
    run_each_test_run 'do' -- $run_each_test_agent ::: ok fail later >/dev/null 2>/dev/null
    run_each_test_calls
) = 'do⏎ok|do⏎fail|do⏎later'

@test "returns nonzero when an item fails" (
    run_each_test_reset
    run_each_test_run 'do' -- $run_each_test_agent ::: ok fail >/dev/null 2>/dev/null
    echo $status
) = 1

@test "stops after the first failure with --fail-fast" (
    run_each_test_reset
    run_each_test_run --fail-fast 'do' -- $run_each_test_agent ::: ok fail later >/dev/null 2>/dev/null
    run_each_test_calls
) = 'do⏎ok|do⏎fail'

@test "runs every item with --jobs 2" (
    run_each_test_reset
    run_each_test_run -j 2 'do' -- $run_each_test_counter ::: a b c >/dev/null 2>/dev/null
    count (cat $run_each_test_count)
) = 3

@test "rejects a missing ::: separator" (
    run_each_test_run 'do' -- $run_each_test_agent 2>/dev/null
    echo $status
) = 1

@test "rejects a missing -- separator" (
    run_each_test_run 'do' ::: a 2>/dev/null
    echo $status
) = 1

@test "routes interactive opencode through opencode.steer" (
    run_each_test_reset
    run_each_test_run 'do' -- $run_each_test_opencode mini --model m ::: a >/dev/null
    string join '|' (string split \n -- (cat $run_each_test_steer_log))
) = 'do⏎a|--|'$run_each_test_opencode'|mini|--model|m|'

@test "rejects interactive opencode with multiple jobs" (
    run_each_test_run -j 2 'do' -- $run_each_test_opencode mini ::: a b >/dev/null 2>/dev/null
    echo $status
) = 1

@test "commits each successful item with the item as the message" (
    run_each_test_reset
    set -l old_pwd $PWD
    cd $run_each_test_repo
    set -lx RUN_EACH_TEST_LOG $run_each_test_log
    set -lx RUN_EACH_TEST_REPO $run_each_test_repo
    run.each --commit 'make' -- $run_each_test_writer ::: one two >/dev/null
    set -l code $status
    cd $old_pwd
    if test $code -ne 0
        echo "run.each failed with $code"
        return
    end
    string join '|' (git -C $run_each_test_repo log --format=%s)
) = 'two|one|init'

@test "--commit refuses a dirty work tree" (
    set -l old_pwd $PWD
    cd $run_each_test_repo
    touch dirty
    set -lx RUN_EACH_TEST_LOG $run_each_test_log
    set -lx RUN_EACH_TEST_REPO $run_each_test_repo
    run.each --commit 'make' -- $run_each_test_writer ::: three >/dev/null 2>/dev/null
    set -l code $status
    rm -f dirty
    cd $old_pwd
    echo $code
) = 1

rm -rf $run_each_test_dir
