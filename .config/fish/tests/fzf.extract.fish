# Tests for fzf.extract's token and line extraction.
# Run with: fishtape ~/.config/fish/tests/fzf.extract.fish

@test "tokens keep quotes, escapes and balanced parentheses" (
    printf '(a | b) "c d" e\\ f\n' | fzf.extract.tokens | string join '|'
) = '(a | b)|"c d"|e\ f'

@test "tokens keep single-quoted text together" (
    printf "\047a b\047 c\n" | fzf.extract.tokens | string join '|'
) = "'a b'|c"

@test "tokens drop trailing punctuation" (
    printf 'url, x.\n' | fzf.extract.tokens | string join '|'
) = 'url|x'

@test "tokens keep internal punctuation" (
    printf 'a,b https://example.com/x?q=1\n' | fzf.extract.tokens | string join '|'
) = 'https://example.com/x?q=1|a,b'

@test "tokens rank paths first, then longer tokens" (
    printf 'x ab a/b abc\n' | fzf.extract.tokens | string join '|'
) = 'a/b|abc|ab|x'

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
