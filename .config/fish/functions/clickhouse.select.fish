# Defined via `source`
function clickhouse.select
    clickhouse local -q "SELECT $argv FORMAT Markdown"
end
