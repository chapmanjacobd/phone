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

function __notif_store_helper
    if set -q NOTIF_STORE_HELPER
        echo $NOTIF_STORE_HELPER
        return
    end
    set --local candidate (path resolve (status dirname)/../../../tasker/notif_store.py)
    if test -f $candidate
        echo $candidate
    else
        echo $HOME/tasker/notif_store.py
    end
end

function __notif_init --argument-names db
    set --local state_dir (path dirname $db)
    mkdir -p $state_dir
    chmod 700 $state_dir

    sqlite3 -init /dev/null $db "
PRAGMA busy_timeout=5000;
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
            if not test -f $spool; and not test -f $spool.importing
                echo "notif: no spool at $spool" >&2
                return 0
            end

            set --local helper (__notif_store_helper)
            if not test -f $helper
                echo "notif: importer not found at $helper" >&2
                return 1
            end
            python3 $helper import --db $db --spool $spool
            or begin
                errlog add notif "notification import failed" 2>/dev/null
                return 1
            end
        case search
            set --local query (string join ' ' -- $argv)
            test -n "$query"
            or begin
                echo "usage: notif search <query>" >&2
                return 2
            end

            __notif_init $db
            set --local parts
            for term in (string split ' ' -- $query)
                set --local safe (string replace -a '"' '""' -- $term)
                set --append parts '"'$safe'"'
            end
            set --local match (string join ' ' -- $parts)
            set --local escaped (string replace -a "'" "''" -- $match)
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
            if not string match --quiet --regex '^[0-9]+$' -- $count
                echo "notif: count must be an integer" >&2
                return 2
            end
            sqlite3 -init /dev/null -json $db "SELECT datetime(ts, 'unixepoch', 'localtime') AS time, app, title, text FROM notifications ORDER BY ts DESC LIMIT $count;" 2>/dev/null \
                | jq --raw-output '.[] | "\(.time) [\(.app)] \(.title) — \(.text)"'
        case stats
            __notif_init $db
            set --local days 7
            if set -q argv[1]
                set days $argv[1]
            end
            if not string match --quiet --regex '^[0-9]+$' -- $days
                echo "notif: days must be an integer" >&2
                return 2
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
                sqlite3 -init /dev/null $db "PRAGMA busy_timeout=5000; DELETE FROM notifications WHERE ts < strftime('%s', 'now', '-$days days'); VACUUM;" >/dev/null
            else
                sqlite3 -init /dev/null $db 'PRAGMA busy_timeout=5000; DELETE FROM notifications; VACUUM;' >/dev/null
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
