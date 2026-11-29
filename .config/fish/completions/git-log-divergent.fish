complete -c git-log-divergent -f -n '__fish_is_nth_token 1' -a '(__fish_git_custom_branches)' -d 'Target ref'
complete -c git-log-divergent -s g -l graph -d 'Show a commit graph instead of one list per side'
