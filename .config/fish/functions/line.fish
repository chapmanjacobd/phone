function line --description 'Print selected lines from stdin or files'
    for arg in $argv
        if not set -q options_done
            switch $arg
                case --
                    set options_done 1
                    continue
                case -h --help
                    printf '%s\n' \
                        'Usage: line SELECTION [FILE ...]' \
                        '       line [FILE ...] SELECTION' \
                        '' \
                        'Print the selected lines from each FILE, or from standard input.' \
                        'A selection is a line number, a range, or a comma-separated list:' \
                        '  3       line 3' \
                        '  2-5     lines 2 through 5' \
                        '  1,3-5   line 1 and lines 3 through 5' \
                        '' \
                        'The selection may come before or after the file names.' \
                        '' \
                        'Examples:' \
                        '  cat notes.txt | line 2-4' \
                        '  line 3 notes.txt' \
                        '  line notes.txt 1,3-5'
                    return 0
                case '-?*'
                    if string match -qr '^-?[0-9]+$' -- $arg
                        echo "line: line number must be a positive integer: $arg" >&2
                    else
                        echo "line: unknown option: $arg" >&2
                    end
                    return 2
            end

            if string match -qr '^[0-9]+(-[0-9]+)?(,[0-9]+(-[0-9]+)?)*$' -- $arg
                if set -q selection
                    echo "line: more than one line selection: $selection $arg" >&2
                    return 2
                end
                set selection $arg
                continue
            end
            if string match -qr '^[0-9,][0-9,-]*$' -- $arg
                echo "line: invalid line selection: $arg" >&2
                return 2
            end
        end

        set -a files $arg
    end

    if not set -q selection
        echo "line: missing line number" >&2
        echo "Try 'line --help' for usage." >&2
        return 2
    end

    for item in (string split , -- $selection)
        set -l bound (string split -m1 - $item)
        set -l low $bound[1]
        set -l high $bound[2]
        test -n "$high"; or set high $low
        if not string match -qr '[1-9]' -- $low; or not string match -qr '[1-9]' -- $high
            echo "line: line numbers must be at least 1: $item" >&2
            return 2
        end
        if test $low -gt $high
            echo "line: invalid range: $item" >&2
            return 2
        end
    end

    set -l extract '
BEGIN {
    n = split(sel, item, ",")
    for (i = 1; i <= n; i++) {
        split(item[i], bound, "-")
        low[i] = bound[1] + 0
        high[i] = bound[2] == "" ? low[i] : bound[2] + 0
        if (high[i] > last) last = high[i]
    }
}
NR > last { exit }
{
    for (i = 1; i <= n; i++)
        if (NR >= low[i] && NR <= high[i]) { print; break }
}
'

    set -l result 0

    if test (count $files) -eq 0
        if test -t 0
            echo "line: reading from the terminal; press Ctrl-D when done" >&2
        end
        awk -v sel=$selection $extract
        or set result 1
        return $result
    end

    for file in $files
        if test "$file" = -
            awk -v sel=$selection $extract
        else if not test -e "$file"
            echo "line: $file: No such file or directory" >&2
            set result 1
            continue
        else if test -d "$file"
            echo "line: $file: Is a directory" >&2
            set result 1
            continue
        else if not test -r "$file"
            echo "line: $file: Permission denied" >&2
            set result 1
            continue
        else
            set -l target $file
            if string match -q -- '-*' $file
                set target ./$file
            end
            awk -v sel=$selection $extract $target
        end
        or set result 1
    end

    return $result
end
