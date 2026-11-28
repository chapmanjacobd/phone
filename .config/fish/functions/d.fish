function d --description 'Resolve a path under the phone sync directory'
    for path in $argv
        echo ~/sync/$path
    end
end
