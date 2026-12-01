# Trim and deduplicate the non-blank lines of stdin for fzf.extract --lines.
#
# The work is done by awk rather than string(1): in fish 4.9 a string builtin
# that is the first stage of a pipeline inside a function does not receive the
# function's stdin.
function fzf.extract.nonblank --description "Print deduplicated non-blank lines from stdin."
    awk '{ sub(/^[ \t]+/, ""); sub(/[ \t\r]+$/, ""); if ($0 != "" && !seen[$0]++) print }'
end
