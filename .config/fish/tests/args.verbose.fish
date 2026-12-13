# Tests for args.verbose. Run with: fishtape ~/.config/fish/tests/args.verbose.fish

@test "numbers arguments from one" (args.verbose a b c | string join '|') = '1: a|2: b|3: c'
@test "keeps spaces inside an argument" (args.verbose 'a b') = '1: a b'
@test "prints nothing without arguments" -z (args.verbose)
