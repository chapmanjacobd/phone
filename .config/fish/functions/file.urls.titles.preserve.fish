# Defined interactively
function file.urls.titles.preserve
    for p in (git modified --staged | grep -i .list)
        ~/bin/files.urls.preserve.titles $p | sponge $p
    end
end
