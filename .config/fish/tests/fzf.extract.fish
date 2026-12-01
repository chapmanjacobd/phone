# Tests for fzf.extract's token and line extraction.
# Run with: fishtape ~/.config/fish/tests/fzf.extract.fish

@test "tokens drop the punctuation surrounding them" (
    printf 'see https://example.com/a, (foo/bar) 42.\n' | fzf.extract.tokens | string join '|'
) = 'see|https://example.com/a|foo/bar|42'

@test "tokens keep internal punctuation" (
    printf 'a,b https://example.com/x?q=1\n' | fzf.extract.tokens | string join '|'
) = 'a,b|https://example.com/x?q=1'

@test "tokens keep the first occurrence" (
    printf '42 7 42\n' | fzf.extract.tokens | string join '|'
) = '42|7'

@test "tokens ignore blank lines" (
    printf '\n \t\n' | fzf.extract.tokens | count
) = 0

@test "lines trim both ends" (
    printf '  keep me  \n\n   \n' | fzf.extract.nonblank | string join '|'
) = 'keep me'

@test "lines keep internal spacing" (
    printf 'a  b\n' | fzf.extract.nonblank
) = 'a  b'

@test "lines keep the first occurrence" (
    printf 'dup\ndup\nunique\n' | fzf.extract.nonblank | string join '|'
) = 'dup|unique'
