complete -c git-wip-message -f
complete -c git-wip-message -l staged -d 'Use staged changes instead of a commit hash'
complete -c git-wip-message -s h -l help -d 'Show help'
complete -c git-wip-message -n 'not __fish_seen_argument -l staged' -a '(__fish_git_custom_revisions)' -d 'Commit'
