# Bump action pins to the newest release that is old enough, rewrite
# softprops/action-gh-release steps to use the gh CLI, then audit the
# workflows. pinact only takes a minimum release age in whole days, so the
# 18 hour cooldown is rounded up to 1 day: a release must be at least 18 hours
# old (and in practice 24) before pinact will adopt it.
#
# Run from anywhere in a repository; all tools operate on the repo root.
# Return 0 unless one of the tools actually failed. zizmor findings are still
# printed but do not make the command fail (--no-exit-codes); drop that flag to
# make findings fail it.
function gh.actions.lint --description 'Update action pins, rewrite release actions to gh, and audit workflows'
    set -l min_age_hours 18
    set -l min_age_days (math "ceil($min_age_hours / 24)")

    if not type -q pinact
        echo 'gh.actions.lint: pinact not found' >&2
        echo '     go install github.com/suzuki-shunsuke/pinact/v5/cmd/pinact@latest' >&2
        return 127
    end
    if not type -q zizmor
        echo 'gh.actions.lint: zizmor not found' >&2
        echo '     see https://docs.zizmor.sh/installation/' >&2
        return 127
    end

    # pinact and zizmor both pick up a token from the environment; share gh's.
    if not set -q GITHUB_TOKEN; and type -q gh
        set -l token (gh auth token 2>/dev/null)
        if test -n "$token"
            set -fx GITHUB_TOKEN $token
        end
    end

    set -l root (git rev-parse --show-toplevel 2>/dev/null)
    test -n "$root"; or set root $PWD

    set -l rc 0
    pushd $root >/dev/null

    echo "==> pinact: update (min age $min_age_hours h -> $min_age_days d)" >&2
    pinact run --update --min-age $min_age_days
    or set rc 1

    if type -q gh.actions.codemod
        echo '==> codemod: release actions -> gh release create' >&2
        gh.actions.codemod --fix
        or set rc 1
    else
        echo 'gh.actions.lint: gh.actions.codemod not found, skipping codemod' >&2
    end

    echo '==> zizmor: audit' >&2
    zizmor --no-exit-codes .
    or set rc 1

    popd >/dev/null
    return $rc
end
