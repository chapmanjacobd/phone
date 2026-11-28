function __funcdel_saved_functions
    set -l dir $__fish_config_dir/functions
    set -l tokens (commandline -opc)

    for i in (seq (count $tokens))
        set -l token $tokens[$i]
        if contains -- $token -d --directory
            and test (count $tokens) -ge (math $i + 1)
            set dir $tokens[(math $i + 1)]
        else if string match -qr '^--directory=' -- $token
            set dir (string replace -- '--directory=' '' $token)
        else if string match -qr '^-d.+' -- $token
            set dir (string replace -- '-d' '' $token)
        end
    end

    for file in $dir/*.fish
        test -f $file
        and string replace -r '.*/' '' -- $file | string replace -r '\.fish$' ''
    end
end

complete -c funcdel -f
complete -c funcdel -s q -l quiet -d 'Do not print the path of each removed function'
complete -c funcdel -s h -l help -d 'Show help'
complete -c funcdel -s d -l directory -r -a '(__fish_complete_directories)' -d 'Directory containing saved function files'
complete -c funcdel -n 'not contains -- (commandline -opc)[-1] -d --directory' -a '(__funcdel_saved_functions)' -d 'Saved function'
