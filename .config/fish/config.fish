# Termux's login sets TMPDIR, but sshd, cron and other non-login entrypoints do
# not. Without it, mkstemp falls back to /tmp, which Android does not allow
# apps to write to.
if not set -q TMPDIR[1]; and set -q PREFIX[1]; and test -d "$PREFIX/tmp"
    set --global --export TMPDIR "$PREFIX/tmp"
end

# crond is supervised by termux-services; do not start a second daemon from
# non-interactive shells.

if not status --is-interactive
    return 0
end

# Color stderr red to distinguish it from stdout. The prebuilt Android arm64
# library is tracked in .local/lib64; see .github/setup.sh to rebuild it for
# another CPU ABI.
if test -f $HOME/.local/lib64/libstderred.so
    if not string match -q -- '*/libstderred.so*' "$LD_PRELOAD"
        if set -q LD_PRELOAD[1]
            set --global --export LD_PRELOAD "$HOME/.local/lib64/libstderred.so:$LD_PRELOAD"
        else
            set --global --export LD_PRELOAD "$HOME/.local/lib64/libstderred.so"
        end
    end
end

################################################################################                  ##
################################################################################ interactive zone ##
################################################################################                  ##

source $__fish_config_dir/abbreviations
fish_config theme choose nothing

# Keep the event handler here: fish only autoloads a function with --on-event
# when something else references it. The body is autoloaded, so running shells
# pick up changes to it on their own.
function fish_prompt_postexec --on-event fish_postexec
    fish_prompt_postexec_body $pipestatus
end

source ~/.config/fish/functions/ls.fish

# fzf.fish falls back to --layout=reverse, putting the prompt at the top.
# Supplying FZF_DEFAULT_OPTS replaces that fallback, so repeat the same options
# with the bottom-up layout used on my desktop. Without this, Ctrl-R and the
# other fzf bindings open with the prompt at the top.
if not set -q FZF_DEFAULT_OPTS; and not set -q FZF_DEFAULT_OPTS_FILE
    set --global --export FZF_DEFAULT_OPTS '--cycle --layout=default --border --height=90% --preview-window=wrap --marker="*"'
end

# Wrap long lines in the Ctrl-F fzf preview.
set --global fzf_directory_opts --preview-window=wrap
set --global fzf_preview_file_cmd 'bat --style=numbers --color=always --wrap=character'
fzf_configure_bindings --directory=\cf --git_status=\cs --git_log=\cg --processes=\cp --history=ctrl-r

# fzf chooses its dark base scheme on a 256-colour terminal. Against the light
# kitty background that leaves several colours too pale, so retune them once for
# every fzf: header/footer/info/prompt text, the current-row background and its
# text, the matched substring, the spinner, the pointer, the marker and the
# label.
if not string match -q -- '*--color*' "$FZF_DEFAULT_OPTS"
    set --global --export FZF_DEFAULT_OPTS "$FZF_DEFAULT_OPTS --color=dark,header:#343434,footer:#343434,info:#4a4a4a,prompt:#00457a,bg+:#4a4a4a,fg+:#ffffff,hl:#003cb4,spinner:#00457a,pointer:#003f9f,marker:#005a00,label:#4a4a4a"
end
bind alt-r history-pager
bind --mode insert alt-r history-pager

# Pick a token (Alt-F) or a whole line (Alt-W) off the screen in kitty or tmux:
# enter inserts at the cursor, Ctrl-C copies, Ctrl-E edits a path, Esc cancels.
bind alt-f fzf.extract
bind --mode insert alt-f fzf.extract
bind alt-w fzf.extract.lines
bind --mode insert alt-w fzf.extract.lines

_env_vars_update_servers

bind ctrl-backspace backward-kill-word
# fish asks terminals for xterm's modifyOtherKeys mode 1. In that mode
# ctrl+backspace has no distinct encoding, and tmux passes it through as
# ctrl-h (^H). autopair rebinds ^H to its backspace wrapper whenever
# fish_key_bindings is set, which happens after this file runs, so rebind it
# from the same event to run last. kitty sends DEL for the Backspace key, so
# Backspace is unaffected. tmux/tmux#5615
if set -q TMUX
    function tmux_ctrl_h_word_kill --on-variable fish_key_bindings
        set --query fish_key_bindings[1] || return
        bind ctrl-h backward-kill-word
        bind --mode insert ctrl-h backward-kill-word
    end
    tmux_ctrl_h_word_kill
end

bind ctrl-left backward-word
bind ctrl-right forward-word
bind ctrl-delete kill-word

# https://github.com/fish-shell/fish-shell/issues/10926#issuecomment-2689671305
bind alt-backspace backward-kill-token
bind alt-right nextd-or-forward-token
bind alt-left prevd-or-backward-token
bind alt-delete kill-token

bind \e, kill-selection backward-kill-token yank yank backward-delete-char

bind ctrl-y redo
bind alt-y yank
bind ctrl-u yank
bind ctrl-k kill-line
bind ctrl-l backward-kill-line

bind ctrl-t transpose-words

# Expand the command substitution or dot token at the cursor, turning
# `echo (pwd)` into `echo /home/xk` and `cd .` into `cd ~/github/`. With
# nothing to expand, keep ctrl-space's default of inserting a space without
# expanding an abbreviation.
bind ctrl-space 'cmdsub.expand; or path.expand; or test -n "$(commandline)" && commandline -i " "'
bind --mode insert ctrl-space 'cmdsub.expand; or path.expand; or test -n "$(commandline)" && commandline -i " "'

function cmd_to_clipboard
    commandline | head -c -1 | cb
end
bind \e\[99\;6u cmd_to_clipboard

function insert_newline
    commandline --insert \n
end
bind --mode default \e\[13\;2u insert_newline
bind --mode insert \e\[13\;2u insert_newline

function insert_previous_command
    commandline --insert -- (history -1)
end
bind \e/ insert_previous_command

source $__fish_config_dir/abbreviations

function multicd
    echo (string repeat -n (math (string length -- $argv[1]) - 1) ../)
end
abbr --add dotdot --regex '^\.\.+$' --function multicd

function last_history_item; echo $history[1]; end
abbr -a !! --position anywhere --function last_history_item

abbr -a --set-cursor=! -- for for\ s\ in\ \*\n!\ \$s\nend

function _abbr_zip
    echo zip -qr (datestamp).zip
end
abbr -a zip --function _abbr_zip

function _abbr_cbargs
    echo echo (cb | string join ' ' | string replace '⏎' '') \| string split "' '"
end
abbr -a cbargs --function _abbr_cbargs

function _abbr_parallel
    echo until.slowly parallel --eta --joblog ~/.jobs/joblog_(date +%Y-%m-%dT%H%M%S).log --shuf --resume-failed --timeout 8000%
end
abbr -a parallel --function _abbr_parallel

abbr_random_line wtv ~/watch
abbr_random_line ltv ~/listen
abbr_random_line links.open ~/links

function _abbr_ltc
    echo 'lt -c'
end
abbr -a ltc --function _abbr_ltc

abbr 4DIRS --set-cursor=! "$(string join \n -- 'for dir in */' 'cd $dir' '!' 'cd ..' 'end')"

# fish 4 embeds its stock functions, so zoxide 0.9.8 can no longer read
# $__fish_data_dir/functions/cd.fish from `zoxide init fish`. Seed the copy it
# expects from the embedded definition. zoxide >= 0.10.0 does this itself.
if not functions -q __zoxide_cd_internal
    if status list-files functions/cd.fish &>/dev/null
        status get-file functions/cd.fish | string replace --regex -- '^function cd\s' 'function __zoxide_cd_internal ' | source
    else
        string replace --regex -- '^function cd\s' 'function __zoxide_cd_internal ' <$__fish_data_dir/functions/cd.fish | source
    end
end
zoxide init fish | source
# Add the worktree fallback used by `z <repo> <branch>`.
source $__fish_config_dir/functions/z.fish

set fish_color_host_remote (~/bin/str_rgb.py $hostname)
