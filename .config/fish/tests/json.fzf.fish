# Tests for json.fzf. Run with: fishtape ~/.config/fish/tests/json.fzf.fish

# Stand-in for fzf: json.fzf only consumes the query printed by --print-query.
function fzf --description 'Test double for json.fzf'
    printf '%s\n' "$JSON_FZF_TEST_QUERY"
end

@test "queries a pretty-printed file by path" (
    set -l file (mktemp)
    printf '{\n  "roles": ["admin", "dev"]\n}\n' >$file
    set -lx JSON_FZF_TEST_QUERY '.roles | length'
    json.fzf $file
    command rm -f $file
) = 2

@test "queries JSON piped on stdin" (
    set -lx JSON_FZF_TEST_QUERY '.count + 1'
    printf '{"count": 41}\n' | json.fzf
) = 42

@test "reads every path given" (
    set -l one (mktemp)
    set -l two (mktemp)
    printf '{"n": 1}\n' >$one
    printf '{"n": 2}\n' >$two
    set -lx JSON_FZF_TEST_QUERY '.n'
    json.fzf $one $two | string join '|'
    command rm -f $one $two
) = '1|2'

@test "raw output leaves strings unquoted" (
    set -lx JSON_FZF_TEST_QUERY '.name'
    printf '{"name": "Ada"}\n' | json.fzf --raw-output
) = Ada

@test "rejects an unreadable path" (
    json.fzf /nonexistent/input.json 2>/dev/null
    echo $status
) = 1
