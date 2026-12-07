# WordNet 3.0 lookup used by the `dictionary` fish function.
#
#   awk -v word=thorough -v dir=/usr/share/wordnet-3.0/dict [-v fallback=1] \
#       -f _dictionary.awk
#
# Prints every synset for the best matching lemma, grouped by part of
# speech.  With fallback=1 it prints one "no WordNet entry" line instead of
# nothing, which the fzf preview pane relies on.
#
# The index.* files map a lemma to decimal byte offsets into the matching
# data.* file, and the offset is the start of the synset's line there.  The
# data is read once per part of speech, comparing $1 (already split by awk)
# rather than running a regex over the long gloss lines.

function hex2dec(s,   i, d, n) {
    n = 0
    s = tolower(s)
    for (i = 1; i <= length(s); i++) {
        d = index("0123456789abcdef", substr(s, i, 1)) - 1
        if (d < 0)
            return -1
        n = n * 16 + d
    }
    return n
}

function add_lemma(l) {
    if (l == "" || (l in cand))
        return
    cand[l] = ++ncand
    ord[ncand] = l
}

# Drop one of a doubled final consonant: runn -> run, stopp -> stop.
function undouble(s) {
    if (length(s) > 2 && substr(s, length(s), 1) == substr(s, length(s) - 1, 1) &&
        substr(s, length(s), 1) ~ /[bcdfghjklmnpqrstvwxyz]/)
        add_lemma(substr(s, 1, length(s) - 1))
}

# Rough version of WordNet's morphy: suffix rules for regular inflections.
# Irregular forms come from the *.exc files and are checked first.
function suffix_forms(w,   n) {
    n = length(w)
    if (w ~ /ies$/)  add_lemma(substr(w, 1, n - 3) "y")
    if (w ~ /ier$/)  add_lemma(substr(w, 1, n - 3) "y")
    if (w ~ /iest$/) add_lemma(substr(w, 1, n - 4) "y")
    if (w ~ /es$/)   add_lemma(substr(w, 1, n - 2))
    if (w ~ /s$/)    add_lemma(substr(w, 1, n - 1))
    if (w ~ /ed$/) {
        add_lemma(substr(w, 1, n - 2))
        add_lemma(substr(w, 1, n - 2) "e")
        undouble(substr(w, 1, n - 2))
    }
    if (w ~ /ing$/) {
        add_lemma(substr(w, 1, n - 3))
        add_lemma(substr(w, 1, n - 3) "e")
        undouble(substr(w, 1, n - 3))
    }
    if (w ~ /er$/) {
        add_lemma(substr(w, 1, n - 2))
        undouble(substr(w, 1, n - 2))
    }
    if (w ~ /est$/) {
        add_lemma(substr(w, 1, n - 3))
        undouble(substr(w, 1, n - 3))
    }
}

BEGIN {
    split("noun verb adj adv", POS, " ")
    split("noun verb adjective adverb", POSDESC, " ")

    word = tolower(word)
    gsub(/[[:space:]]+/, "_", word)

    # Irregular inflections first, then the regular suffix rules.
    for (p = 1; p <= 4; p++) {
        f = dir "/" POS[p] ".exc"
        while ((getline < f) > 0)
            if ($1 != "" && !($1 in exc))
                exc[$1] = $2
        close(f)
    }

    add_lemma(word)
    if (word in exc)
        add_lemma(exc[word])
    suffix_forms(word)

    # One pass over every index file: collect the offsets of every candidate
    # lemma, remembering which candidates actually occur.
    for (p = 1; p <= 4; p++) {
        f = dir "/index." POS[p]
        while ((getline < f) > 0) {
            if (!($1 in cand))
                continue
            if (!($1 in found)) {
                found[$1] = 1
                firstfound[++nfound] = $1
            }
            key = $1 SUBSEP POS[p]
            scnt = $3 + 0
            pcnt = $4 + 0
            start = 7 + pcnt
            for (j = 1; j <= scnt; j++)
                offs[key, j] = $(start + j - 1) + 0
            noffs[key] = scnt
        }
        close(f)
    }

    # The lowest-numbered candidate that exists wins: exact spelling, then
    # the exception file, then the suffix guesses.
    resolved = ""
    for (i = 1; i <= ncand; i++)
        if (ord[i] in found) {
            resolved = ord[i]
            break
        }

    if (resolved == "") {
        if (fallback)
            printf "%s - no WordNet entry\n", word
        exit 0
    }

    disp = resolved
    gsub(/_/, " ", disp)
    worddisp = word
    gsub(/_/, " ", worddisp)

    shown = 0
    for (p = 1; p <= 4; p++) {
        key = resolved SUBSEP POS[p]
        cnt = noffs[key] + 0
        if (cnt == 0)
            continue

        f = dir "/data." POS[p]
        split("", wanted)
        for (j = 1; j <= cnt; j++)
            wanted[offs[key, j]] = 1
        while ((getline < f) > 0)
            if (($1 + 0) in wanted)
                data[$1 + 0] = $0
        close(f)

        if (shown++)
            printf "\n"
        printf "%s - %s\n", disp, POSDESC[p]

        for (j = 1; j <= cnt; j++) {
            line = data[offs[key, j]]
            sep = index(line, "|")
            if (sep == 0)
                continue

            gloss = substr(line, sep + 1)
            sub(/^[[:space:]]+/, "", gloss)
            sub(/[[:space:]]+$/, "", gloss)

            split(substr(line, 1, sep - 1), t, " ")
            wc = hex2dec(t[4])
            also = ""
            for (k = 0; k < wc; k++) {
                w = t[5 + 2 * k]
                gsub(/_/, " ", w)
                if (w != disp && w != worddisp)
                    also = also (also == "" ? "" : ", ") w
            }

            printf "  %d. %s\n", j, gloss
            if (also != "")
                printf "     also: %s\n", also
        }
    }
}
