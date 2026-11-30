# Tests for fish_postexec_pipestatus. Run with: fishtape ~/.config/fish/tests/fish_postexec_pipestatus.fish

function pipestatus_test_output
    fish_postexec_pipestatus $argv | string replace --all --regex '\x1b\[[0-9;]*m' ''
end

@test "prints nothing for a single successful command" -z (pipestatus_test_output 0)
@test "prints a single failure" (pipestatus_test_output 1) = '[1]'
@test "keeps every status in a partial-failure pipeline" (pipestatus_test_output 1 0) = '[1|0]'
@test "keeps a successful pipeline status when an earlier command failed" (pipestatus_test_output 0 1 0) = '[0|1|0]'
@test "names a signal status" (pipestatus_test_output 130) = '[130/SIGINT]'
