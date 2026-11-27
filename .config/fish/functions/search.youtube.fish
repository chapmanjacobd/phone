# Defined interactively
function search.youtube --wraps='yt'
    yt-dlp --flat-playlist ytsearch20:"$argv" --print "%(url)s    %(title)s"
end
