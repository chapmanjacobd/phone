function dictionary --description 'Look up an English word in WordNet, or fuzzy-pick one'
    set -l dict /usr/share/wordnet-3.0/dict
    set -l lookup $__fish_config_dir/functions/_dictionary.awk

    if not test -r $dict/index.noun -a -r $lookup
        echo 'dictionary: WordNet data missing; install it with: sudo dnf install wordnet' >&2
        return 1
    end

    # Direct lookup.
    if set -q argv[1]
        set -l word (string lower -- (string join ' ' -- $argv))

        set -l entry (awk -v word=$word -v dir=$dict -f $lookup | string collect)
        if test -n "$entry"
            printf '%s\n' "$entry"
            return 0
        end

        # A real word that WordNet never defined (proper nouns, hyphenations).
        if test -r /usr/share/dict/words; and rg -Fxq -- $word /usr/share/dict/words
            printf '%s - no WordNet entry\n' $word
            return 0
        end

        # Not in the word list either: offer hunspell's spelling suggestions.
        set -l fixes (printf '%s\n' $word |
            hunspell -d en_US -a 2>/dev/null |
            sed -n 's/^& [^ ]* [0-9]* [0-9]*: //p' |
            string split ', ')

        if not set -q fixes[1]
            printf '%s - no such word\n' $word >&2
            return 1
        end

        printf '%s - not in WordNet; did you mean:\n' $word
        printf '  %s\n' $fixes
        set -l guess (awk -v word=$fixes[1] -v dir=$dict -f $lookup | string collect)
        if test -n "$guess"
            printf '\n%s\n' "$guess"
        end
        return 0
    end

    if not test -r /usr/share/dict/words
        echo 'dictionary: no word list; install it with: sudo dnf install words' >&2
        return 1
    end

    # Interactive: fuzzy-pick a spelling, preview its definition, and look up
    # the chosen word when Enter is pressed.
    set -l preview "awk -v word={} -v dir=$dict -v fallback=1 -f $lookup"
    set -l opts --prompt='word> ' \
        --preview=$preview \
        --preview-window='right,55%,wrap' \
        --header='enter: definition   ctrl-y: copy   esc: cancel'

    if command -q wl-copy
        set -a opts '--bind=ctrl-y:execute-silent(printf %s {} | wl-copy)+abort'
    else if command -q xclip
        set -a opts '--bind=ctrl-y:execute-silent(printf %s {} | xclip -selection clipboard)+abort'
    end

    set -l picked (fzf $opts < /usr/share/dict/words)
    test -n "$picked"; or return 0

    for word in $picked
        dictionary $word
    end
end
