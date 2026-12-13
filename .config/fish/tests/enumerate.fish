# Tests for enumerate. Run with: fishtape ~/.config/fish/tests/enumerate.fish

function enumerate_test_output
    enumerate $argv | string join '|'
end

@test "numbers arguments from one" (enumerate_test_output a b c) = (printf '1\ta|2\tb|3\tc')
@test "keeps spaces inside an argument" (enumerate_test_output 'a b') = (printf '1\ta b')
@test "prints nothing without arguments" -z (enumerate_test_output)
