function wt --wraps='lb'
    lb play video -L1 --refresh --player termux-open --db ~/lb/video.db $argv
end
