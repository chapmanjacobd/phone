# Defined interactively
function db.scan --argument-names path
    lb db add fs --filesystem ~/disks/(path basename -- $path).fs.duckdb $path
    lb db add fs --video ~/disks/(path basename -- $path).wt.duckdb $path
    # lb db add fs --audio ~/disks/(path basename -- $path).lt.duckdb $path
end
