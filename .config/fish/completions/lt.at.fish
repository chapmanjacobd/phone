complete -c lt.at -f
complete -c lt.at -n '__fish_is_nth_token 1' -a next -d 'Delete the playing file and play the next one'
complete -c lt.at -n '__fish_is_nth_token 1' -a stop -d 'Stop playback'
complete -c lt.at -n '__fish_is_nth_token 1' -a pause -d 'Toggle playback'
complete -c lt.at -n '__fish_is_nth_token 1' -a play -d 'Toggle playback'
complete -c lt.at -n '__fish_is_nth_token 1' -a now -d 'Show what is playing'
