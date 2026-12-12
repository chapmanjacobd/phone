# Defined in /home/xk/.config/fish/functions/organize.fish.all.fish @ line 1
function organize.fish.all
    for f in ~/.config/fish/functions/*.fish
        fish_indent -w $f
    end

    for f in ~/mc/*.txt
        sort --unique --stable --ignore-case $f | sed '/^$/d' | sponge $f
    end

    for f in (fd -elist . ~/j/)
        file.sub sorted "$f"
    end

    for f in ~/j/lists/people.*list
        unique "$f" | lines.sort.by.lastname | sponge "$f"
    end
end
