function links.open
    ssh -t pakon sync_links

    for url in (ssh pakon lb links open /home/xk/mc/links.db -w 'play_count=0' --cluster -c p1 --browser print)
        open-browser.sh "$url"
        sleep 1
    end

    ssh -t pakon wip.commit.auto /home/xk/mc/
    ssh -t pakon sync_links
end
