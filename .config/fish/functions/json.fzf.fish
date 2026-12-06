# Interactive jq scratchpad: edit a jq filter in fzf and watch the result
# update in the preview pane. Enter prints the result through a pager, or to
# stdout when it is redirected; Esc cancels.
#
#   json.fzf export.json
#   json.fzf a.json b.json
#   cat export.json | json.fzf
#   json.fzf < export.json
#
# Use --raw-output (-r) for jq's raw string output.
function json.fzf --description "Browse JSON with a live jq filter in fzf."
    argparse 'r/raw-output' -- $argv
    or return 2

    set -l jq_opts
    set -q _flag_raw_output; and set -a jq_opts --raw-output

    set -l sources $argv
    set -l tmpdir
    if test (count $sources) -eq 0
        if isatty stdin
            echo 'usage: json.fzf [-r] [FILE ...]' >&2
            echo '       ... | json.fzf [-r]' >&2
            return 2
        end

        set tmpdir (mktemp -d)
        or return 1
        set sources $tmpdir/input.json
        cat >$sources
        or begin
            command rm -rf -- $tmpdir
            return 1
        end
    else
        for source in $sources
            if not test -r $source
                echo "json.fzf: cannot read: $source" >&2
                return 1
            end
        end
    end

    # fzf runs the preview through $SHELL, so quote each path as one argument.
    set -l escaped_sources (string escape -- $sources | string join ' ')
    set -l preview (string join -- ' ' jq -C $jq_opts -- '{q}' $escaped_sources)

    set -l out (printf 'x\n' | _fzf_wrapper \
        --disabled \
        --print-query \
        --query '.' \
        --preview "$preview" \
        --preview-window 'up:99%:wrap' \
        --header 'type a jq filter · enter prints · esc cancels')
    set -l fzf_status $status
    if test $fzf_status -ne 0
        test -z "$tmpdir"; or command rm -rf -- $tmpdir
        return $fzf_status
    end

    set -l query $out[1]
    test -z "$query"; and set query '.'

    set -l jq_status 0
    if isatty stdout
        jq $jq_opts -- "$query" $sources | bat --language=json --style=plain --color=always
        set jq_status $pipestatus[1]
    else
        jq $jq_opts -- "$query" $sources
        set jq_status $status
    end

    test -z "$tmpdir"; or command rm -rf -- $tmpdir
    return $jq_status
end
