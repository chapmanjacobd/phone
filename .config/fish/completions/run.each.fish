complete -c run.each -f
complete -c run.each -s j -l jobs -x -a '1 2 4 8' -d 'Maximum number of items to run at once'
complete -c run.each -l commit -d 'Commit after each successful item'
complete -c run.each -l fail-fast -d 'Stop after the first failure'
complete -c run.each -s h -l help -d 'Show help'
complete -c run.each -n 'contains -- -- (commandline -opc); and not contains -- ::: (commandline -opc)' -a ':::' -d 'Start the item list'
complete -c run.each -n 'contains -- -- (commandline -opc); and not contains -- ::: (commandline -opc)' -a '(__fish_complete_command)' -d 'Agent command'
complete -c run.each -n 'contains -- ::: (commandline -opc)' -a '(__fish_complete_path)' -d 'Item'
