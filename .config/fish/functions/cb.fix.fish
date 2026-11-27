function cb.fix
    string replace --all --regex '\s{2,}' '\n' -- (termux-clipboard-get) | termux-clipboard-set
end
