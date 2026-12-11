complete -c git-added -f -n '__fish_is_nth_token 1' -a '(__fish_git_custom_revisions)' -d 'Commit or range'
complete -c git-added -l staged -d 'Match staged working-tree additions'
complete -c git-added -l unstaged -d 'Match unstaged working-tree additions'
complete -c git-added -l both -d 'Match either side of git status'
