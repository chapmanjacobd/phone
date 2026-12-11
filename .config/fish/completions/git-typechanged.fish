complete -c git-typechanged -f -n '__fish_is_nth_token 1' -a '(__fish_git_custom_revisions)' -d 'Commit or range'
complete -c git-typechanged -l staged -d 'Match staged working-tree type changes'
complete -c git-typechanged -l unstaged -d 'Match unstaged working-tree type changes'
complete -c git-typechanged -l both -d 'Match either side of git status'
