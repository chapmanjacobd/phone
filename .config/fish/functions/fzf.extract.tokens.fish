# Tokenise captured screen text for fzf.extract.
#
# Split on runs of whitespace, trim the punctuation that surrounds a token in
# prose (a URL followed by a comma, a path in parentheses), drop empties and
# keep the first occurrence of each token.
function fzf.extract.tokens --description "Print deduplicated tokens from stdin."
    grep -oE '[^[:space:]]+' \
        | string trim -c ".,;:!?\"'()[]{}<>" \
        | string match -rv '^$' \
        | awk '!seen[$0]++'
end
