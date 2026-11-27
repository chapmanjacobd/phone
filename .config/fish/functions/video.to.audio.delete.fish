# Defined via `source`
function video.to.audio.delete
    video.to.audio $argv; and trash-put "$argv[1]"
end
