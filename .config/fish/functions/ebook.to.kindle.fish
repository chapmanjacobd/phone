function ebook.to.kindle --description 'Convert ebooks to AZW3 and move them to the Kindle documents folder'
    set -l dest /run/media/xk/Kindle/documents

    if test (count $argv) -eq 0
        echo 'usage: ebook.to.kindle FILE...' >&2
        return 2
    end

    if not test -d "$dest"
        echo "ebook.to.kindle: destination not found: $dest" >&2
        return 1
    end

    if not command -q ebook-convert
        echo 'ebook.to.kindle: ebook-convert not found' >&2
        return 1
    end

    set -l tempdir (mktemp -d)
    or return

    set -l ret 0

    for file in $argv
        if not test -f "$file"
            echo "ebook.to.kindle: not a file: $file" >&2
            set ret 1
            continue
        end

        set -l name (path change-extension .azw3 (path basename "$file"))
        set -l out "$tempdir/$name"

        echo "Converting $file -> $name"
        if not ebook-convert "$file" "$out"
            echo "ebook.to.kindle: conversion failed: $file" >&2
            set ret 1
            continue
        end

        if not command mv -f -- "$out" "$dest/$name"
            echo "ebook.to.kindle: move failed: $file" >&2
            set ret 1
        end
    end

    rm -rf -- "$tempdir"
    return $ret
end
