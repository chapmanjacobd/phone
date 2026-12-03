# Tests for _z_prefer_root, the z wrapper's preference for a repository root
# or worktree over one of its subdirectories.
# Run with: fishtape ~/.config/fish/tests/z.prefer.root.fish

function __zoxide_pwd
    pwd -L
end
source $__fish_config_dir/functions/z.fish

set -g base (mktemp -d)
set -g repo $base/repo
set -g worktree $base/worktrees/captiveportal/samsung

mkdir -p $repo
git -C $repo init -q
git -C $repo config user.email test@example.com
git -C $repo config user.name test
git -C $repo commit -q --allow-empty -m init
git -C $repo branch captiveportal/samsung
mkdir -p $repo/roles/captiveportal
git -C $repo worktree add -q $worktree captiveportal/samsung

@test "prefers a worktree whose branch matches the query" (_z_prefer_root $repo/roles/captiveportal captiveportal) = $worktree
@test "keeps a subdirectory when no root or branch matches" (_z_prefer_root $repo/roles/captiveportal roles; echo $status) = 1

git -C $repo worktree remove --force $worktree
rm -rf $base
