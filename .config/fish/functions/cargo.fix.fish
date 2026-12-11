# Defined interactively
function cargo.fix
    cargo fix --broken-code --allow-dirty && cargo clippy --fix --allow-dirty
end
