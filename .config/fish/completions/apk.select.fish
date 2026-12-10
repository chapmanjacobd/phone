# Completions for apk.select.
#
# The Android command is a positional argument, not a fish subcommand, so these
# helpers skip apk.select's own options (and their values) before counting
# positional arguments.

function __fish_apk_select_positional --argument-names index
    set -l tokens (commandline -opc)
    set -e tokens[1]
    set -l positional
    while set -q tokens[1]
        switch $tokens[1]
            case -u --user -H --ssh -x --exclude-from -X --exclude
                set -e tokens[1..2]
            case '--user=*' '--ssh=*' '--exclude-from=*' '--exclude=*'
                set -e tokens[1]
            case '-*'
                set -e tokens[1]
            case '*'
                set -a positional $tokens[1]
                set -e tokens[1]
        end
    end
    set -q positional[$index]; and echo $positional[$index]
end

function __fish_apk_select_needs_option_value
    set -l tokens (commandline -opc)
    test (count $tokens) -ge 2; or return 1
    contains -- $tokens[-1] -u --user -H --ssh -x --exclude-from -X --exclude
end

function __fish_apk_select_previous_is
    set -l tokens (commandline -opc)
    test (count $tokens) -ge 2; or return 1
    contains -- $tokens[-1] $argv
end

function __fish_apk_select_command_missing
    not __fish_apk_select_positional 1
    and not __fish_apk_select_needs_option_value
end

function __fish_apk_select_command_is --argument-names command
    set -l first_arg (__fish_apk_select_positional 1)
    set -l second_arg (__fish_apk_select_positional 2)
    test "$first_arg" = "$command"
    and test -z "$second_arg"
    and not __fish_apk_select_needs_option_value
end

function __fish_apk_select_subcommand_is --argument-names first second
    set -l first_arg (__fish_apk_select_positional 1)
    set -l second_arg (__fish_apk_select_positional 2)
    set -l third_arg (__fish_apk_select_positional 3)
    test "$first_arg" = "$first"
    and test "$second_arg" = "$second"
    and test -z "$third_arg"
    and not __fish_apk_select_needs_option_value
end

# apk.select options
complete -c apk.select -n '__fish_apk_select_command_missing' -s t -l third-party -d 'Only non-system packages'
complete -c apk.select -n '__fish_apk_select_command_missing' -s s -l system -d 'Only system packages'
complete -c apk.select -n '__fish_apk_select_command_missing' -s d -l disabled -d 'Only disabled packages'
complete -c apk.select -n '__fish_apk_select_command_missing' -s e -l enabled -d 'Only enabled packages'
complete -c apk.select -n '__fish_apk_select_command_missing; or __fish_apk_select_previous_is -u --user' -s u -l user -x -a '0 10 11 12 current' -d 'Android user'
complete -c apk.select -n '__fish_apk_select_command_missing; or __fish_apk_select_previous_is -H --ssh' -s H -l ssh -x -a '(__fish_print_hostnames)' -d 'Run rish over SSH'
complete -c apk.select -n '__fish_apk_select_command_missing; or __fish_apk_select_previous_is -x --exclude-from' -s x -l exclude-from -r -F -d 'Exclude packages listed in a file'
complete -c apk.select -n '__fish_apk_select_command_missing; or __fish_apk_select_previous_is -X --exclude' -s X -l exclude -x -d 'Exclude a package'
complete -c apk.select -n '__fish_apk_select_command_missing' -s n -l dry-run -d 'Print commands instead of running them'
complete -c apk.select -n '__fish_apk_select_command_missing' -s h -l help -d 'Show help'

# Android commands available through rish
complete -c apk.select -f -n '__fish_apk_select_command_missing' -a am -d 'Activity manager'
complete -c apk.select -f -n '__fish_apk_select_command_missing' -a pm -d 'Package manager'
complete -c apk.select -f -n '__fish_apk_select_command_missing' -a cmd -d 'Run a system service command'
complete -c apk.select -f -n '__fish_apk_select_command_missing' -a dumpsys -d 'Dump system service state'
complete -c apk.select -f -n '__fish_apk_select_command_missing' -a settings -d 'Read or write settings'
complete -c apk.select -f -n '__fish_apk_select_command_missing' -a appops -d 'Manage app ops'
complete -c apk.select -f -n '__fish_apk_select_command_missing' -a input -d 'Send input events'
complete -c apk.select -f -n '__fish_apk_select_command_missing' -a wm -d 'Window manager'
complete -c apk.select -f -n '__fish_apk_select_command_missing' -a svc -d 'Control radios and power'
complete -c apk.select -f -n '__fish_apk_select_command_missing' -a monkey -d 'Stress test apps'
complete -c apk.select -f -n '__fish_apk_select_command_missing' -a '(__fish_complete_command)' -d 'Other command'

# am subcommands
complete -c apk.select -f -n '__fish_apk_select_command_is am' -a 'start start-activity start-service start-foreground-service broadcast force-stop kill kill-all stop-app restart set-standby-bucket get-standby-bucket set-inactive get-inactive set-debug-app clear-debug-app monitor screen-compat display stack task move-task resize-task swap instrument trace profile dumpheap set-watch-heap clear-watch-heap bug-report crash make-uid-idle get-uid-state set-uid-state get-config set-config show-bg show-args get-current-user clear-exit-info'

# pm subcommands
complete -c apk.select -f -n '__fish_apk_select_command_is pm' -a 'list install uninstall clear enable disable disable-user grant revoke path dump get-installer set-installer get-max-users hide unhide suspend unsuspend install-existing uninstall-system-updates set-permission-flags clear-permission-flags get-permission-flags reset-permissions get-app-links set-app-links verify-app-links trim-caches move-package create-user remove-user get-user-restriction set-user-restriction clear-user-restriction'

# pm list subcommands
complete -c apk.select -f -n '__fish_apk_select_subcommand_is pm list' -a 'packages permissions users features libraries instrumentation targets staged-sessions'

# cmd services
complete -c apk.select -f -n '__fish_apk_select_command_is cmd' -a 'package activity appops deviceidle battery power net wifi display input notification role settings media audio jobscheduler alarm window statusbar uimode autofill clipboard usage telephony vibrator webviewupdate device_policy locksettings overlay people runtime serial tethering trust wallpaper bugreport dropbox mount rollback shortcut slice'

# cmd package subcommands
complete -c apk.select -f -n '__fish_apk_select_subcommand_is cmd package' -a 'list path dump install uninstall clear enable disable disable-user grant revoke compile bg-dexopt-job force-dex-opt set-home-activity set-installer get-installer resolve-activity query-activities query-services query-receivers resolve-service get-app-links set-app-links verify-app-links trim-caches move-package create-user remove-user get-user-restriction set-user-restriction clear-user-restriction get-max-users has-feature install-existing uninstall-system-updates'

# cmd appops subcommands
complete -c apk.select -f -n '__fish_apk_select_subcommand_is cmd appops' -a 'get set reset reset-all get-op set-op reset-op reset-user get-package set-package get-uid set-uid query watch note-op start-watching stop-watching'
