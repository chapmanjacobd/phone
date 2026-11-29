complete -c git-diff-divergent -f -n '__fish_is_nth_token 1' -a '(__fish_git_custom_branches)' -d 'Target ref'
complete -c git-diff-divergent -w 'git log'
