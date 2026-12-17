function file.progress --description 'Monitor a file and show its average size-change rate'
    if test (count $argv) -ne 1
        printf 'usage: file.progress FILE\n' >&2
        return 2
    end

    set -l file $argv[1]
    if not test -f "$file"
        printf 'file.progress: not a regular file: %s\n' "$file" >&2
        return 1
    end

    set -l start_size (command stat -c %s -- "$file")
    or begin
        printf 'file.progress: unable to read file size: %s\n' "$file" >&2
        return 1
    end
    set -l start_time (date +%s)

    while true
        sleep 1

        set -l current_size (command stat -c %s -- "$file")
        or begin
            printf '\nfile.progress: unable to read file size: %s\n' "$file" >&2
            return 1
        end

        set -l elapsed (math (date +%s) - $start_time)
        set -l rate (math -s0 "($current_size - $start_size) / $elapsed")
        set -l size_display (numfmt --to=iec-i --suffix=B -- "$current_size")
        set -l rate_display (numfmt --to=iec-i --suffix=B -- "$rate")
        printf '\rsize: %s | average: %s/s' "$size_display" "$rate_display"
    end
end
