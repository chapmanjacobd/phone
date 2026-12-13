function line --description 'Print the Nth line from stdin or files'
    for arg in $argv
        if not set -q options_done
            switch $arg
                case --
                    set options_done 1
                    continue
                case -h --help
                    printf '%s\n' \
                        'Usage: line LINE_NUMBER [FILE ...]' \
                        '       line [FILE ...] LINE_NUMBER' \
                        '' \
                        'Print the LINE_NUMBER-th line from each FILE, or from standard input.' \
                        'The line number may come before or after the file names.' \
                        '' \
                        'Examples:' \
                        '  cat notes.txt | line 3' \
                        '  line 3 notes.txt' \
                        '  line notes.txt 3'
                    return 0
                case '-?*'
                    if string match -qr '^-?[0-9]+$' -- $arg
                        echo "line: line number must be a positive integer: $arg" >&2
                    else
                        echo "line: unknown option: $arg" >&2
                    end
                    return 2
            end

            if string match -qr '^[0-9]+$' -- $arg
                if set -q number
                    echo "line: more than one line number: $number $arg" >&2
                    return 2
                end
                set number $arg
                continue
            end
        end

        set -a files $arg
    end

    if not set -q number
        echo "line: missing line number" >&2
        echo "Try 'line --help' for usage." >&2
        return 2
    end
    if not string match -qr '[1-9]' -- $number
        echo "line: line number must be at least 1: $number" >&2
        return 2
    end

    set -l result 0

    if test (count $files) -eq 0
        if test -t 0
            echo "line: reading from the terminal; press Ctrl-D when done" >&2
        end
        awk -v n=$number 'NR == n { print; exit }'
        or set result 1
        return $result
    end

    for file in $files
        if test "$file" = -
            awk -v n=$number 'NR == n { print; exit }'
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
            awk -v n=$number 'NR == n { print; exit }' $target
        end
        or set result 1
    end

    return $result
end
