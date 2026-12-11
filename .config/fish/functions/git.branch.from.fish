function git.branch.from --description 'Create a local branch from a GitHub branch URL (fetch from that fork)'
    set -l usage 'Usage: git.branch.from <github-url | owner/repo:branch | owner/repo branch> [-b LOCAL] [--reset] [--no-checkout]

Fetches <branch> from a fork or other repository on GitHub and checks it out
as a local branch, named after the branch unless -b/--branch says otherwise.

Accepted sources:
  https://github.com/OWNER/REPO/commits/BRANCH
  https://github.com/OWNER/REPO/tree/BRANCH[/path...]
  https://github.com/OWNER/REPO/blob/BRANCH/path...
  OWNER/REPO:BRANCH
  OWNER/REPO BRANCH

Options:
  -b, --branch NAME  Local branch name (default: the remote branch name)
  -r, --reset        Discard local commits that are not on the remote branch
  -n, --no-checkout  Create or update the branch without switching to it
  -h, --help         Show this help'

    set -l options h/help b/branch= r/reset n/no-checkout
    argparse $options -- $argv; or return 2

    if set -q _flag_help
        printf '%s\n' $usage
        return 0
    end

    set -l source $argv[1]
    if test -z "$source"
        printf 'git.branch.from: no URL given\n\n%s\n' $usage >&2
        return 2
    end

    git rev-parse --git-dir >/dev/null 2>&1
    or begin
        echo 'git.branch.from: not inside a git repository' >&2
        return 1
    end

    # Split the source into OWNER/REPO, plus whatever follows.
    set -l host github.com
    set -l rest $source
    if string match -qr '^[a-zA-Z]+://' -- $rest
        set host (string replace -r '^[a-zA-Z]+://([^/]+).*$' '$1' -- $rest)
        set rest (string replace -r '^[a-zA-Z]+://[^/]+/?' '' -- $rest)
    else if string match -qr '^[^@/ ]+@[^:]+:' -- $rest
        # git@github.com:OWNER/REPO form
        set host (string replace -r '^[^@/ ]+@([^:]+):.*$' '$1' -- $rest)
        set rest (string replace -r '^[^@/ ]+@[^:]+:' '' -- $rest)
    end

    if test -z "$host"
        echo "git.branch.from: cannot parse a host out of '$source'" >&2
        return 2
    end

    set -l parts (string split -m 2 / -- $rest)
    if test (count $parts) -lt 2
        echo "git.branch.from: expected OWNER/REPO in '$source'" >&2
        return 2
    end

    set -l owner $parts[1]
    set -l repo $parts[2]
    set -l ref

    # OWNER/REPO:BRANCH shorthand
    if string match -q -- '*:*' $repo
        set ref (string replace -r '^[^:]*:' '' -- $repo)
        set repo (string replace -r ':.*$' '' -- $repo)
    end
    set repo (string replace -r '\.git$' '' -- $repo)

    if set -q parts[3]
        set -l kind (string split -m 1 / -- $parts[3])[1]
        set -l after (string replace -r '^[^/]+/?' '' -- $parts[3])
        switch $kind
            case commits tree blob
                # Branch names may contain slashes, and /tree/ and /blob/ URLs may
                # carry a path after the branch; the branch list below resolves it.
                set ref $after
            case '*'
                test -z "$ref"; and set ref $parts[3]
        end
    end

    if test -z "$ref"; and set -q argv[2]
        set ref $argv[2]
    end
    if test -z "$ref"
        echo "git.branch.from: no branch name in '$source'" >&2
        return 2
    end

    set -l url "https://$host/$owner/$repo.git"
    set -l remote_refs (git ls-remote --heads $url 2>&1)
    if test $status -ne 0
        printf 'git.branch.from: cannot list branches of %s\n%s\n' "$owner/$repo" $remote_refs >&2
        return 1
    end

    set -l branches
    for line in $remote_refs
        set -a branches (string replace -r '^[0-9a-fA-F]+[[:space:]]+refs/heads/' '' -- $line)
    end

    # Exact match first, then the longest branch that the remainder starts with,
    # which is how a /tree/<branch>/<path> URL resolves to <branch>.
    set -l branch
    if contains -- $ref $branches
        set branch $ref
    else
        for name in $branches
            string match -q -- "$name/*" $ref; or continue
            if test -z "$branch"; or test (string length -- $name) -gt (string length -- $branch)
                set branch $name
            end
        end
    end

    if test -z "$branch"
        printf 'git.branch.from: %s has no branch matching %s\n' "$owner/$repo" $ref >&2
        printf 'Branches: %s\n' (string join ', ' $branches) >&2
        return 1
    end

    set -l local $branch
    if set -q _flag_branch
        set local $_flag_branch
    end

    printf 'fetching %s %s\n' "$owner/$repo" $branch >&2
    git fetch --no-tags $url refs/heads/$branch
    or begin
        printf 'git.branch.from: fetch of %s %s failed\n' "$owner/$repo" $branch >&2
        return 1
    end

    set -l tip (git rev-parse FETCH_HEAD)
    set -l old
    if git rev-parse --verify --quiet refs/heads/$local >/dev/null
        set old (git rev-parse refs/heads/$local)
        if test "$old" != "$tip"
            if not git merge-base --is-ancestor $old $tip
                if set -q _flag_reset
                    set -l dropped (git rev-list --count $tip..$old)
                    printf 'resetting %s, dropping %s local commit(s)\n' $local $dropped >&2
                else
                    printf 'git.branch.from: local branch %s has commits that %s %s does not\n' \
                        $local $owner/$repo $branch >&2
                    printf 'Re-run with --reset to discard them, or -b NAME to keep %s.\n' $local >&2
                    return 1
                end
            end
        end
    end

    if set -q _flag_no_checkout
        if test -n "$old"
            git branch --force $local $tip
        else
            git branch $local $tip
        end
        or return 1
    else
        if test -n "$old"
            git switch --quiet $local
            or return 1
            if test "$old" != "$tip"
                if git merge-base --is-ancestor $old $tip
                    git merge --quiet --ff-only $tip
                else
                    git reset --quiet --hard $tip
                end
                or return 1
            end
        else
            git switch --quiet --create $local $tip
            or return 1
        end
    end

    if test -n "$old"; and test "$old" != "$tip"
        set -l added (git log --oneline --no-decorate $old..$tip)
        if set -q added[1]
            printf '\nnew commits:\n'
            printf '  %s\n' $added
        end
    end

    printf '\n%s at %s, from %s %s\n' $local (string sub -l 7 $tip) $owner/$repo $branch
end
