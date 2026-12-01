# Open each picked path in $EDITOR, honouring a trailing :line or :line:col.
function fzf.extract.edit --description "Edit the picked paths, with :line suffixes."
    set -l editor $EDITOR
    test -z "$editor"; and set editor vi

    for pick in $argv
        set -l path $pick
        set -l line
        if string match -qr '^(.+):([0-9]+)(:[0-9]+)?$' -- $pick
            set -l base (string replace -r ':[0-9]+(:[0-9]+)?$' '' -- $pick)
            if test -e (string replace -r '^~(?=/|$)' $HOME -- $base)
                set path $base
                set line (string replace -r '^.*:([0-9]+)(:[0-9]+)?$' '$1' -- $pick)
            end
        end

        set -l file (string replace -r '^~(?=/|$)' $HOME -- $path)
        if not test -e "$file"
            echo "fzf.extract: no such path: $pick" >&2
            continue
        end

        set -l command "command $editor"
        test -n "$line"; and set command "$command +$line"
        eval "$command "(string escape -- $file)
    end
end
