function path.expand.token --description 'Print where a dot token at the cursor points'
    # path.expand.token BUFFER CURSOR BASE HOME
    #
    # Prints two lines: the 0-based offset where the dot token starts and the
    # directory to insert. Returns 1 when the text before CURSOR does not end
    # in a standalone run of dots. A run of n dots means n-1 levels up from
    # BASE; HOME is shown as ~ when it is a prefix.
    if test "$argv[1]" = --
        set --erase argv[1]
    end
    if test (count $argv) -ne 4
        printf '%s\n' 'usage: path.expand.token BUFFER CURSOR BASE HOME' >&2
        return 2
    end

    set -l buffer $argv[1]
    set -l cursor $argv[2]
    set -l base $argv[3]
    set -l home $argv[4]

    set -l start $cursor
    while test $start -gt 0
        set -l char (string sub --start=$start --length=1 -- $buffer)
        if test "$char" != '.'
            break
        end
        set start (math $start - 1)
    end

    set -l dots (math $cursor - $start)
    if test $dots -eq 0
        return 1
    end

    # Only a whole token expands: the dots must start after whitespace or a
    # command separator, not in the middle of another word or inside quotes.
    if test $start -gt 0
        set -l before (string sub --start=$start --length=1 -- $buffer)
        if not string match -qr -- '^[[:space:];|&<>(]$' "$before"
            return 1
        end
    end

    # `.` is the current directory, `..` its parent, and each extra dot goes
    # one more level up. `path dirname` keeps the logical, symlink-preserving
    # spelling that $PWD uses.
    set -l levels (math $dots - 1)
    set -l directory $base
    while test $levels -gt 0
        set directory (path dirname -- $directory)
        set levels (math $levels - 1)
    end

    set -l display $directory
    if test -n "$home"
        if test "$directory" = "$home"
            set display '~'
        else
            set -l home_prefix "$home/"
            if test (string sub --length=(string length -- "$home_prefix") -- $directory) = "$home_prefix"
                set display (string replace -- "$home_prefix" '~/' "$directory")
            end
        end
    end

    # Leave the text after the cursor usable: `cd .<key>src` should work, and
    # an existing slash must not be doubled.
    set -l following ''
    if test $cursor -lt (string length -- $buffer)
        set following (string sub --start=(math $cursor + 1) --length=1 -- $buffer)
    end
    if test "$following" != /; and not string match -q -- '*/' "$display"
        set display "$display/"
    end

    printf '%s\n%s\n' $start $display
end
