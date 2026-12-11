# Tests for branchname. Run with: fishtape ~/.config/fish/tests/branchname.fish

@test "keeps a name without spaces" (git.branch.name plain) = plain
@test "replaces the first space with a slash" (git.branch.name 'fix the bug') = fix/the-bug
@test "keeps an existing slash" (git.branch.name 'feature/x y') = feature/x/y
@test "replaces later spaces with dashes" (git.branch.name 'a b c') = a/b-c
@test "replaces consecutive spaces with a dash after the first" (git.branch.name 'a  b c') = a/-b-c
@test "prints nothing for an empty name" -z (git.branch.name '')
