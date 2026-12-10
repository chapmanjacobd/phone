# Tests for apk.select completions.
# Run with: fishtape ~/.config/fish/tests/apk.select.completions.fish

source $__fish_config_dir/functions/apk.select.fish
source $__fish_config_dir/completions/apk.select.fish

function apk_select_complete
    complete -C $argv | string match --regex '^[^\t]+'
end

@test "offers package filters" (
    apk_select_complete 'apk.select --third' | string match --regex '^--third-party'
) = '--third-party'

@test "offers Android commands before the command" (
    apk_select_complete 'apk.select ' | string match --regex '^pm$'
) = 'pm'

@test "offers commands after an option value" (
    apk_select_complete 'apk.select --user 10 ' | string match --regex '^cmd$'
) = 'cmd'

@test "offers exclude-from option" (
    apk_select_complete 'apk.select --exclude-f' | string match --regex '^--exclude-from$'
) = '--exclude-from'

@test "offers commands after an exclude file" (
    apk_select_complete 'apk.select --exclude-from /tmp/excludes.txt ' | string match --regex '^cmd$'
) = 'cmd'

@test "offers commands after an excluded package" (
    apk_select_complete 'apk.select --exclude com.example.app ' | string match --regex '^cmd$'
) = 'cmd'

@test "offers am subcommands" (
    apk_select_complete 'apk.select am ' | string match --regex '^force-stop$'
) = 'force-stop'

@test "offers pm list subcommands" (
    apk_select_complete 'apk.select pm list ' | string match --regex '^packages$'
) = 'packages'

@test "offers cmd package subcommands" (
    apk_select_complete 'apk.select cmd package ' | string match --regex '^compile$'
) = 'compile'

@test "offers Android users for --user" (
    apk_select_complete 'apk.select --user ' | string match --regex '^current$'
) = 'current'

@test "does not offer commands while completing an option value" -z (
    apk_select_complete 'apk.select --user ' | string match --regex '^am$'
)
