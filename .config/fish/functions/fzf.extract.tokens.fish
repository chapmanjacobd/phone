# Tokenise captured screen text for fzf.extract.
#
# Split on whitespace that is not inside single quotes, double quotes, a
# backslash escape or a balanced (command substitution). The token keeps its
# quotes, backslashes and parentheses, so a pick can be inserted verbatim.
# Trim the punctuation that trails a token in prose, drop empties and keep the
# first occurrence.
#
# Rank paths/URLs first, then longer tokens above short words, with screen
# order breaking ties. The rank is encoded as a fixed-width key so sort(1) can
# order thousands of tokens without the quadratic cost of an in-awk sort.
function fzf.extract.tokens --description "Print ranked, deduplicated tokens from stdin."
    awk '
        BEGIN { SQ = sprintf("%c", 39); DQ = "\""; BS = sprintf("%c", 92) }

        function emit(t) {
            sub(/[.,;:!?]+$/, "", t)
            if (t != "" && !seen[t]++) {
                item[++n] = t
                path[n] = (t ~ /\//)
                len[n] = length(t)
            }
        }

        {
            line = $0
            sub(/\r$/, "", line)
            tok = ""; mode = 0; depth = 0
            for (i = 1; i <= length(line); i++) {
                c = substr(line, i, 1)

                if (mode == 1) {
                    tok = tok c
                    if (c == BS && i < length(line)) tok = tok substr(line, ++i, 1)
                    else if (c == SQ) mode = 0
                    continue
                }
                if (mode == 2) {
                    tok = tok c
                    if (c == BS && i < length(line)) tok = tok substr(line, ++i, 1)
                    else if (c == DQ) mode = 0
                    continue
                }
                if (c == BS) {
                    tok = tok c
                    if (i < length(line)) tok = tok substr(line, ++i, 1)
                    continue
                }
                if (c == SQ) { mode = 1; tok = tok c; continue }
                if (c == DQ) { mode = 2; tok = tok c; continue }
                if (c == "(") { depth++; tok = tok c; continue }
                if (c == ")") { if (depth > 0) depth--; tok = tok c; continue }
                if ((c == " " || c == "\t") && depth == 0) { emit(tok); tok = ""; continue }
                tok = tok c
            }
            emit(tok)
        }

        END {
            for (i = 1; i <= n; i++) {
                l = len[i] > 99999 ? 99999 : len[i]
                printf "%d%05d%08d %s\n", path[i] ? 0 : 1, 99999 - l, i, item[i]
            }
        }
    ' | sort -k1,1 | cut -c16-
end
