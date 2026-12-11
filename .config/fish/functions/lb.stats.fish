# Defined in /home/xk/.config/fish/functions/library-stats.fish @ line 2
function lb.stats
    for db in ~/lb/fs/tax.db ~/lb/fs/video.db
        echo $db
        lb play video --db $db -p a
        echo $db deleted
        lb play video --db $db -w time_deleted'>'0 -p a
    end

    for db in ~/lb/fs/tax_sounds.db ~/lb/fs/audio.db
        echo $db
        lb play audio --db $db -p a
        echo $db deleted
        lb play audio --db $db -w time_deleted'>'0 -p a
        echo $db played
        lb play audio --db $db -w play_count'>'0 -p a
    end

    echo bigdirs
    for db in ~/lb/fs/tax.db ~/lb/fs/video.db ~/lb/fs/tax_sounds.db ~/lb/fs/audio.db
        echo $db
        lb folder large --db $db -L 5
    end

    links.db.stats ~/mc/cine.db ~/mc/links.db ~/mc/music.db ~/mc/tv.db ~/lb/sites/manual/*.db
    dl.status ~/lb/dl/tax_sounds.db ~/lb/dl/video.db ~/lb/dl/tax.db ~/lb/dl/91_New_Art.db ~/lb/dl/audio.db ~/lb/dl/61_Photos_Unsorted.db
end
