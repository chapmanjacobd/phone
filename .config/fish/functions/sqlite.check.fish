# Defined interactively
function sqlite.check
    for db in $argv
        echo $db
        sqlite3 $db 'PRAGMA integrity_check'
    end
end
