# Tests for wip.commit.auto. Run with: fishtape ~/.config/fish/tests/wip.commit.auto.fish

function wipp_test_repo
    set -l repo (mktemp -d)
    command git -c commit.gpgsign=false -C $repo init -q
    command git -C $repo config user.email test@example.com
    command git -C $repo config user.name Test
    echo one >$repo/a.txt
    command git -C $repo add a.txt
    command git -c commit.gpgsign=false -C $repo commit -q -m initial
    echo two >>$repo/a.txt
    echo $repo
end

# Keep the test hermetic: no remote to pull from or push to, and no signing key.
function git
    switch $argv[1]
        case pull push
            return 0
        case commit-tree
            command git (string match -v -- -S $argv)
        case '*'
            command git $argv
    end
end

function gum
    return 0
end

@test "changes into the directory argument" (begin
    set -l repo (wipp_test_repo)
    set -l old $PWD
    cd (mktemp -d)
    wip.commit.auto $repo >/dev/null
    set -l landed different
    test $PWD = $repo; and set landed same
    echo $landed
    cd $old
    rm -rf $repo
end) = same

@test "commits in the directory argument" (begin
    set -l repo (wipp_test_repo)
    set -l old $PWD
    wip.commit.auto $repo >/dev/null
    command git -C $repo rev-list --count HEAD
    cd $old
    rm -rf $repo
end) = 2

@test "commits in the current directory without an argument" (begin
    set -l repo (wipp_test_repo)
    set -l old $PWD
    cd $repo
    wip.commit.auto >/dev/null
    command git rev-list --count HEAD
    cd $old
    rm -rf $repo
end) = 2
