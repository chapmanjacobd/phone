# Defined in /home/xk/.config/fish/functions/cargo.uninstall.fish @ line 2, copied in /home/xk/.config/fish/functions/funccp.fish @ line 3
function go.uninstall
    for arg in $argv
        file.lines.filter ~/.github/go_installed $arg
        rm -- (command which $arg)
    end
end
