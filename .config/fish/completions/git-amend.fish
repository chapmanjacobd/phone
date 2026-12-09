complete -c git-amend -f
complete -c git-amend -s h -l help -d 'Show usage'
complete -c git-amend -s n -l dry-run -d 'Print the plan without changing history'
complete -c git-amend -s y -l yes -d 'Do not prompt for confirmation'
complete -c git-amend -l no-backup -d 'Do not create a backup branch'
complete -c git-amend -s v -l verbose -d 'Log every git command'
complete -c git-amend -n '__fish_is_nth_token 1' -a '(__fish_git_custom_commits)' -d 'Commit to fold into its parent'
