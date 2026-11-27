function video.to.x264
    ffmpeg -i "$argv" -vcodec libx264 -acodec aac (path.new "$argv")
end
