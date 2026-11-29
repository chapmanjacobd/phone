function __notif_db_path
    set --local state_dir $HOME/.local/state/tasker
    if set -q XDG_STATE_HOME
        set state_dir $XDG_STATE_HOME/tasker
    end
    echo $state_dir/notifications.db
end

function __notif_spool_path
    if set -q NOTIF_SPOOL
        echo $NOTIF_SPOOL
    else
        echo /sdcard/Documents/.tasker-notifications.tsv
    end
end

function __notif_init --argument-names db
    set --local state_dir (path dirname $db)
    mkdir -p $state_dir
    chmod 700 $state_dir

    sqlite3 -init /dev/null $db "
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY,
    ts INTEGER NOT NULL,
    app TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS notifications_ts ON notifications(ts);
CREATE VIRTUAL TABLE IF NOT EXISTS notifications_fts USING fts5(
    title, text, content='notifications', content_rowid='id'
);
CREATE TRIGGER IF NOT EXISTS notifications_ai AFTER INSERT ON notifications BEGIN
    INSERT INTO notifications_fts(rowid, title, text)
    VALUES (new.id, new.title, new.text);
END;
CREATE TRIGGER IF NOT EXISTS notifications_ad AFTER DELETE ON notifications BEGIN
    INSERT INTO notifications_fts(notifications_fts, rowid, title, text)
    VALUES ('delete', old.id, old.title, old.text);
END;
CREATE TRIGGER IF NOT EXISTS notifications_au AFTER UPDATE ON notifications BEGIN
    INSERT INTO notifications_fts(notifications_fts, rowid, title, text)
    VALUES ('delete', old.id, old.title, old.text);
    INSERT INTO notifications_fts(rowid, title, text)
    VALUES (new.id, new.title, new.text);
END;
" >/dev/null
    chmod 600 $db
end

function notif --description 'Import and search the notification archive'
    set --local db (__notif_db_path)
    set --local spool (__notif_spool_path)
    set --local command $argv[1]
    set --erase argv[1]

    switch $command
        case import
            test -f $spool
            or begin
                echo "notif: no spool at $spool" >&2
                return 0
            end

            __notif_init $db
            set --local importing $spool.importing
            mv $spool $importing
            or return 1

            set --local sql (mktemp)
            echo 'BEGIN;' >$sql
            set --local count 0
            while read --line line
                set --local fields (string split \t -- $line)
                if test (count $fields) -lt 4
                    errlog add notif "malformed spool line: $line" 2>/dev/null
                    continue
                end

                set --local ts $fields[1]
                string match --quiet --regex '^[0-9]+$' -- $ts
                or set ts (date +%s)

                set --local app (string replace -a "'" "''" -- $fields[2])
                set --local title (string replace -a "'" "''" -- $fields[3])
                set --local text (string replace -a "'" "''" -- $fields[4])
                echo "INSERT INTO notifications(ts, app, title, text) VALUES ($ts, '$app', '$title', '$text');" >>$sql
                set count (math $count + 1)
            end <$importing

            if test $count -gt 0
                echo 'COMMIT;' >>$sql
                if sqlite3 -init /dev/null $db <$sql
                    rm -f $importing $sql
                    echo "imported $count notification(s)"
                    return 0
                end

                cat $importing >>$spool
                rm -f $importing $sql
                errlog add notif "notification import failed"
                return 1
            end

            rm -f $importing $sql
            echo "no notifications to import"
        case search
            set --local query (string join ' ' -- $argv)
            test -n "$query"
            or begin
                echo "usage: notif search <query>" >&2
                return 2
            end

            __notif_init $db
            set --local escaped (string replace -a "'" "''" -- $query)
            set --local sql "SELECT datetime(ts, 'unixepoch', 'localtime') AS time, app, title, text FROM notifications WHERE id IN (SELECT rowid FROM notifications_fts WHERE notifications_fts MATCH '$escaped') ORDER BY ts DESC LIMIT 50;"
            set --local output (sqlite3 -init /dev/null -json $db $sql 2>/dev/null)
            if test $status -ne 0
                set --local like (string replace -a "'" "''" -- $query)
                set output (sqlite3 -init /dev/null -json $db "SELECT datetime(ts, 'unixepoch', 'localtime') AS time, app, title, text FROM notifications WHERE title LIKE '%$like%' OR text LIKE '%$like%' ORDER BY ts DESC LIMIT 50;" 2>/dev/null)
            end

            if test -z "$output"; or test "$output" = '[]'
                echo "no matches"
            else
                echo $output | jq --raw-output '.[] | "\(.time) [\(.app)] \(.title) — \(.text)"'
            end
        case tail
            __notif_init $db
            set --local count 20
            if set -q argv[1]
                set count $argv[1]
            end
            sqlite3 -init /dev/null -json $db "SELECT datetime(ts, 'unixepoch', 'localtime') AS time, app, title, text FROM notifications ORDER BY ts DESC LIMIT $count;" 2>/dev/null \
                | jq --raw-output '.[] | "\(.time) [\(.app)] \(.title) — \(.text)"'
        case stats
            __notif_init $db
            set --local days 7
            if set -q argv[1]
                set days $argv[1]
            end
            sqlite3 -init /dev/null -json $db "SELECT app, count(*) AS count FROM notifications WHERE ts >= strftime('%s', 'now', '-$days days') GROUP BY app ORDER BY count DESC;" 2>/dev/null \
                | jq --raw-output '.[] | "\(.count)\t\(.app)"'
        case clear
            __notif_init $db
            if set -q argv[1]
                set --local days $argv[1]
                if not string match --quiet --regex '^[0-9]+$' -- $days
                    echo "notif: days must be an integer" >&2
                    return 2
                end
                sqlite3 -init /dev/null $db "DELETE FROM notifications WHERE ts < strftime('%s', 'now', '-$days days');"
            else
                sqlite3 -init /dev/null $db 'DELETE FROM notifications;'
            end
        case path
            echo $db
        case spool
            echo $spool
        case '*'
            echo "usage: notif import | search <query> | tail [count] | stats [days] | clear [days] | path | spool" >&2
            return 2
    end
end
