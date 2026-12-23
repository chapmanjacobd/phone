# Defined in /home/xk/.config/fish/functions/library-stats.fish @ line 2
function lb.stats
    for db in ~/lb/tax.db ~/lb/video.db
        echo $db
        lb play video --db $db -p a
        echo $db deleted
        lb play video --db $db -w time_deleted'>'0 -p a
    end

    for db in ~/lb/tax_sounds.db ~/lb/audio.db
        echo $db
        lb play audio --db $db -p a
        echo $db deleted
        lb play audio --db $db -w time_deleted'>'0 -p a
        echo $db played
        lb play audio --db $db -w play_count'>'0 -p a
    end

    echo bigdirs
    for db in ~/lb/tax.db ~/lb/video.db ~/lb/tax_sounds.db ~/lb/audio.db
        echo $db
        lb folder large --db $db -L 5
    end
end
