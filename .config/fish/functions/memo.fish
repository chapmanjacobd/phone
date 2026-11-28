function memo --argument num
    if test -n "$num"
        if test -f ~/memo/$num
            cat ~/memo/$num
        else
            echo Memo $num not found
        end
    else
        set file (path.increment ~/memo/)
        cb >$file
        echo Saved memo (path basename $file)
    end
end
