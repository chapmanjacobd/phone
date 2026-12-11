# Defined interactively
function cargo.install --wraps='cargo install'
    cargo install --locked $argv
    and echo $argv | string split ' ' >>~/.github/cargo_installed

    sort --unique --ignore-case ~/.github/cargo_installed | sponge ~/.github/cargo_installed
end
