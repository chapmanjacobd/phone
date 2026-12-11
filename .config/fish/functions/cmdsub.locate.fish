function cmdsub.locate --description 'Print the command substitution containing a cursor position'
    # cmdsub.locate BUFFER CURSOR
    #
    # Prints "START END KIND QUOTED" and returns 0 when BUFFER has a command
    # substitution at or around CURSOR. START and END are 1-based character
    # indexes of the opening and closing characters, KIND is plain for (cmd) or
    # dollar for $(cmd), and QUOTED is yes when the substitution is inside
    # double quotes. Nested substitutions resolve to the innermost one.
    if test "$argv[1]" = --
        set --erase argv[1]
    end
    if test (count $argv) -ne 2
        printf '%s\n' 'usage: cmdsub.locate BUFFER CURSOR' >&2
        return 2
    end

    set -l buffer $argv[1]
    set -l cursor $argv[2]

    set -l chars (string split '' -- $buffer)
    set -l char_count (count $chars)
    set -l depth 0
    set -l starts
    set -l kinds
    # Quote state per substitution depth: index 1 is the top level, index
    # depth+1 is the substitution currently being scanned.
    set -l quotes ''
    set -l match_start 0
    set -l match_end 0
    set -l match_kind ''
    set -l match_quoted no

    set -l i 0
    while test $i -lt $char_count
        set i (math $i + 1)
        set -l char $chars[$i]
        set -l next ''
        if test $i -lt $char_count
            set next $chars[(math $i + 1)]
        end
        set -l prev ''
        if test $i -gt 1
            set prev $chars[(math $i - 1)]
        end
        set -l quote $quotes[(math $depth + 1)]

        # A backslash escapes the next character, except in single quotes.
        if test "$char" = "\\"; and test "$quote" != "'"
            set i (math $i + 1)
            continue
        end

        if test "$quote" = "'"
            if test "$char" = "'"
                set quotes[(math $depth + 1)] ''
            end
            continue
        end

        if test "$quote" = '"'
            if test "$char" = '"'
                set quotes[(math $depth + 1)] ''
            else if test "$char" = '$'; and test "$next" = '('
                set depth (math $depth + 1)
                set starts[$depth] $i
                set kinds[$depth] dollar
                set quotes[(math $depth + 1)] ''
                set i (math $i + 1)
            end
            continue
        end

        switch $char
            case "'"
                set quotes[(math $depth + 1)] "'"
            case '"'
                set quotes[(math $depth + 1)] '"'
            case '#'
                # A # at the start of a token comments out the rest of the line.
                if test $i -eq 1; or string match -qr -- '^[[:space:];|&]$' "$prev"
                    while test $i -lt $char_count
                        set -l following $chars[(math $i + 1)]
                        if test "$following" = \n
                            break
                        end
                        set i (math $i + 1)
                    end
                end
            case '$'
                if test "$next" = '('
                    set depth (math $depth + 1)
                    set starts[$depth] $i
                    set kinds[$depth] dollar
                    set quotes[(math $depth + 1)] ''
                    set i (math $i + 1)
                end
            case '('
                set depth (math $depth + 1)
                set starts[$depth] $i
                set kinds[$depth] plain
                set quotes[(math $depth + 1)] ''
            case ')'
                if test $depth -gt 0
                    if test $cursor -ge $starts[$depth]; and test $cursor -le $i
                        if test $starts[$depth] -ge $match_start
                            set match_start $starts[$depth]
                            set match_end $i
                            set match_kind $kinds[$depth]
                            # The frame being closed is unquoted, so its
                            # parent's quote state lives at index $depth.
                            if test "$quotes[$depth]" = '"'
                                set match_quoted yes
                            else
                                set match_quoted no
                            end
                        end
                    end
                    set depth (math $depth - 1)
                end
        end
    end

    if test $match_start -eq 0
        return 1
    end

    echo $match_start $match_end $match_kind $match_quoted
end
