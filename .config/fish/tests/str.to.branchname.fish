# Tests for str.to.branchname. Run with: fishtape ~/.config/fish/tests/str.to.branchname.fish

@test "keeps a name without spaces" (str.to.branchname plain) = plain
@test "replaces the first space with a slash" (str.to.branchname 'fix the bug') = fix/the-bug
@test "keeps an existing slash" (str.to.branchname 'feature/x y') = feature/x/y
@test "replaces later spaces with dashes" (str.to.branchname 'a b c') = a/b-c
@test "replaces consecutive spaces with a dash after the first" (str.to.branchname 'a  b c') = a/-b-c
@test "prints nothing for an empty name" -z (str.to.branchname '')
