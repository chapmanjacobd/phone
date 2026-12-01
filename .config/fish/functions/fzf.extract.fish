# Pick a token off the screen of the current kitty window or tmux pane and put
# it on the command line at the cursor, like the Ctrl-F directory picker.
#
#   enter    insert the pick(s), separated by spaces
#   ctrl-a   mark every match of the current query
#   ctrl-c   copy the pick(s) to the clipboard (newline separated)
#   ctrl-e   open a picked path in $EDITOR, honouring :line
#   tab      mark one pick
#   esc      cancel
#
# In tmux the pane is captured with its scrollback. In plain kitty the window
# text is read over kitty's remote control, trimmed to the same depth.
function fzf.extract --description "Pick tokens or lines off the screen with fzf."
    argparse 'l/lines' 'd/depth=' -- $argv
    or return 2

    set -l depth 200
    set -q FZF_EXTRACT_DEPTH; and set depth $FZF_EXTRACT_DEPTH
    set -q _flag_depth; and set depth $_flag_depth

    # Read the screen before fzf covers it.
    set -l text
    if set -q TMUX
        set text (tmux capture-pane -pJ -S -$depth 2>/dev/null)
    else if set -q KITTY_WINDOW_ID
        set text (kitty @ get-text --self --extent=all 2>/dev/null | tail -n $depth)
    end

    if test (count $text) -eq 0
        echo 'fzf.extract: no screen to read; run this in kitty or tmux' >&2
        return 1
    end

    set -l items
    set -l prompt 'Extract> '
    if set -q _flag_lines
        set items (printf '%s\n' $text | fzf.extract.nonblank)
        set prompt 'Line> '
    else
        set items (printf '%s\n' $text | fzf.extract.tokens)
    end

    if test (count $items) -eq 0
        commandline --function repaint
        return 1
    end

    # fzf's dark scheme paints the header in ANSI 109 (#87afaf), which washes
    # out on a light terminal. Use a dark gray that reads on both backgrounds.
    set -l out (printf '%s\n' $items | _fzf_wrapper --multi \
        --bind ctrl-a:toggle-all --expect=ctrl-c,ctrl-e \
        --color='header:#3a3a3a' \
        --prompt="$prompt" \
        --header='enter insert · ctrl-a all · ctrl-c copy · ctrl-e edit · tab mark · esc cancel')
    set -l fzf_status $status

    if test $fzf_status -ne 0
        commandline --function repaint
        return $fzf_status
    end

    set -l key $out[1]
    set -l picks $out[2..-1]

    if test -z "$key"
        if test (count $picks) -gt 0
            commandline --insert -- (string join ' ' $picks)
        end
    else if test "$key" = ctrl-c
        if test (count $picks) -gt 0
            printf '%s\n' $picks | cb
        end
    else if test "$key" = ctrl-e
        commandline --function repaint
        fzf.extract.edit $picks
    end

    commandline --function repaint
end
