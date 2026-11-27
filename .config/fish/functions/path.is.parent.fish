function path.is.parent --description 'Check if a given [parent] path is above a given [child]' --argument parent child
    set parent (readlink -f -- "$parent" | string trim -r -c '/')
    set child (readlink -f -- "$child" | string trim -r -c '/')

    if string match -q --regex "^$parent/" "$child/"
        return 0
    else
        return 1
    end
end
