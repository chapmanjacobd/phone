function apt.uninstall --wraps='apt install'
    for arg in $argv
        file.lines.filter ~/.github/apt_installed $arg
    end
    apt remove $argv
end
