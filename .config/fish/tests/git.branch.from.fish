# Tests for git.branch.from. Run with: fishtape ~/.config/fish/tests/git.branch.from.fish
#
# Network tests use octocat/Hello-World, a tiny public repository whose default
# branch is master, so a real fetch stays fast and stable.

# Runs $body inside a fresh throwaway repository, in its own fish process so that
# the cd and any process state cannot leak into the next test.
function __branch_from_repo --argument-names body
    fish -c 'set dir (mktemp -d); cd $dir
        git init --quiet --initial-branch=trunk
        '$body
end

@test "fails without a URL" (fish -c 'git.branch.from >/dev/null 2>&1; echo $status') = 2

@test "fails outside a git repository" (fish -c 'cd (mktemp -d); git.branch.from octocat/Hello-World:master 2>/dev/null; echo $status') = 1

@test "fails when the URL names no branch" (__branch_from_repo 'git.branch.from octocat/Hello-World 2>/dev/null; echo $status') = 2

@test "fails when the branch does not exist" (__branch_from_repo 'git.branch.from octocat/Hello-World:no-such-branch --no-checkout 2>/dev/null; echo $status') = 1

@test "creates the local branch with --no-checkout" (__branch_from_repo '
        git.branch.from https://github.com/octocat/Hello-World/commits/master --no-checkout --branch hello >/dev/null 2>&1
        and git branch --format "%(refname:short)"') = hello

@test "leaves the current branch alone with --no-checkout" (__branch_from_repo '
        git.branch.from https://github.com/octocat/Hello-World/commits/master --no-checkout --branch hello >/dev/null 2>&1
        and git symbolic-ref --short HEAD') = trunk

@test "resolves a /tree/ URL with a trailing path to the branch" (__branch_from_repo '
        git.branch.from https://github.com/octocat/Hello-World/tree/master/README.md --no-checkout >/dev/null 2>&1
        and git branch --format "%(refname:short)"') = master

@test "refuses to drop local commits without --reset" (__branch_from_repo '
        git.branch.from https://github.com/octocat/Hello-World/commits/master --branch hello >/dev/null 2>&1
        git -c user.name=test -c user.email=test@example.com commit --quiet --allow-empty --message "local only"
        git.branch.from https://github.com/octocat/Hello-World/commits/master --branch hello >/dev/null 2>&1
        echo $status') = 1

@test "--reset leaves the branch at the remote tip" (__branch_from_repo '
        git.branch.from https://github.com/octocat/Hello-World/commits/master --branch hello >/dev/null 2>&1
        git -c user.name=test -c user.email=test@example.com commit --quiet --allow-empty --message "local only"
        git.branch.from https://github.com/octocat/Hello-World/commits/master --branch hello --reset >/dev/null 2>&1
        git rev-parse refs/heads/hello') = (git ls-remote https://github.com/octocat/Hello-World refs/heads/master | string split \t | head -1)
