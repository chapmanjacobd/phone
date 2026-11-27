# Tests for prompt_git_pwd. Run with: fishtape ~/.config/fish/tests/prompt_git_pwd.fish

set -l repo (mktemp -d)
git -C $repo init -q
mkdir -p $repo/sub/dir
set -l name (basename $repo)

cd $repo
@test "shows the repo root as name colon" (prompt_git_pwd (pwd -P)) = "$name:/"

cd $repo/sub/dir
@test "shows a repo subdirectory relative to the root" (prompt_git_pwd (pwd -P)) = "$name:/sub/dir"

cd /tmp
@test "leaves a path outside a repo unchanged" (prompt_git_pwd /tmp/example) = /tmp/example

rm -rf $repo
