function abbr.dedupe
    awk '
/^[[:space:]]*abbr[[:space:]]/ {
    name = ""
    for (i = 2; i <= NF; i++) {
        if ($i == "--") { name = $(i+1); break }
        if ($i ~ /^-(c|f|p|r|s)$/ || $i ~ /^--(command|function|position|regex|set-cursor)$/) { i++; continue }
        if ($i ~ /^-/) { continue }
        name = $i
        break
    }
    if (name != "" && seen[name]++) next
}
{ print }
' ~/.config/fish/abbreviations > ~/.config/fish/abbreviations.tmp && mv ~/.config/fish/abbreviations.tmp ~/.config/fish/abbreviations
end
