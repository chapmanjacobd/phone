# Defined interactively
function wget.single
    for url in $argv
        timeout 5m wget2 --user-agent="$(urls.useragent)" --span-hosts -v "$url"
    end
end
