# Test that `zg -` follows fish's previous-directory history.
# Run with: fishtape ~/.config/fish/tests/zg.previous.fish

source $__fish_config_dir/functions/zg.fish

set -l base (mktemp -d)
set -l repo "$base/repo"
set -l worktree "$base/worktree"

git init -q --initial-branch=main "$repo"
git -C "$repo" config user.email test@example.com
git -C "$repo" config user.name test
git -C "$repo" commit -q --allow-empty -m init
git -C "$repo" worktree add -q -b feature "$worktree" HEAD

cd "$repo"
cd "$worktree"
zg -

@test "returns to the previous worktree directory" (pwd) = $repo

git -C "$repo" worktree remove --force "$worktree"
rm -rf "$base"
