# Defined interactively
function progress.ffmpeg
    for pid in (pgrep -f ffmpeg)
        progress -p $pid
    end
end
