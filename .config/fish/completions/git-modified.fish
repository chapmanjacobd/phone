complete -c git-modified -f -n '__fish_is_nth_token 1' -a '(__fish_git_custom_revisions)' -d 'Commit or range'
complete -c git-modified -l staged -d 'Match staged working-tree modifications'
complete -c git-modified -l unstaged -d 'Match unstaged working-tree modifications'
complete -c git-modified -l both -d 'Match either side of git status'
