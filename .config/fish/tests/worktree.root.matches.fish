# Tests for _worktree_root_matches, used by z.fish to decide whether a
# repository root or worktree matches a query.
# Run with: fishtape ~/.config/fish/tests/worktree.root.matches.fish

source $__fish_config_dir/functions/_worktree_helpers.fish

@test "matches a keyword in the worktree path" (_worktree_root_matches /home/user/.git-worktrees/iiab/captiveportal/samsung captiveportal/samsung captiveportal; echo $status) = 0
@test "matches a keyword in the branch name" (_worktree_root_matches /tmp/scratch feature/foo feature; echo $status) = 0
@test "requires every keyword to match" (_worktree_root_matches /home/user/.git-worktrees/iiab/captiveportal/samsung captiveportal/samsung captiveportal docs; echo $status) = 1
@test "ignores case" (_worktree_root_matches /home/user/.git-worktrees/ENV/Release release-env env; echo $status) = 0
@test "matches a branch name with a slash" (_worktree_root_matches /tmp/scratch captiveportal/samsung captiveportal/samsung; echo $status) = 0
@test "rejects a keyword in neither path nor branch" (_worktree_root_matches /home/user/.git-worktrees/iiab/captiveportal/samsung captiveportal/samsung roles; echo $status) = 1
