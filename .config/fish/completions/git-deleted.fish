complete -c git-deleted -f -n '__fish_is_nth_token 1' -a '(__fish_git_custom_revisions)' -d 'Commit or range'
complete -c git-deleted -l staged -d 'Match staged working-tree deletions'
complete -c git-deleted -l unstaged -d 'Match unstaged working-tree deletions'
complete -c git-deleted -l both -d 'Match either side of git status'
