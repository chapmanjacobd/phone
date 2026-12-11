# Defined interactively
function logs.nginx.useragent
    awk -F'"' '{print $6}'
end
