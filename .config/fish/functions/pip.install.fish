# Defined in /home/xk/.config/fish/functions/pip.install.fish @ line 2
function pip.install --wraps='pip install'
    pip install $argv
    and echo $argv | string split ' ' >>~/.github/pip_installed
    sort --unique --ignore-case ~/.github/pip_installed | sponge ~/.github/pip_installed
end
