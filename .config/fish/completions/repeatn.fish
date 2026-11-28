complete -c repeatn -f
complete -c repeatn -n '__fish_is_nth_token 1' -a '1 2 3 5 10' -d 'Repeat count'
complete -c repeatn -n '__fish_is_nth_token 2' -a '(__fish_complete_command)' -d 'Command to repeat'
