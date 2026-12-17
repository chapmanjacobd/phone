complete -c git-branch-review -f
complete -c git-branch-review -s h -l help -d 'Show usage'
complete -c git-branch-review -l dry-run -d 'List branches without showing diffs or changing anything'
complete -c git-branch-review -s y -l yes -d 'Delete selected branches without confirmation'
complete -c git-branch-review -n '__fish_is_nth_token 1' -a '(__fish_git_custom_branches)' -d 'Base branch'
