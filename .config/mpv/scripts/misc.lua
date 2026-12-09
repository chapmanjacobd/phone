-- random seek
mp.add_key_binding("shift+i", "random-seek-duration", function()
    local duration = mp.get_property_number("duration")
    mp.commandv("seek", math.random() * duration, "absolute")
end)
mp.add_key_binding("shift+o", "random-seek", function()
    mp.commandv("seek", math.random() * 10, "relative-percent")
end)

-- hide subs if same as audio (similar to --subs-with-matching-audio)
-- only touch sub-visibility when this script hid the subtitles itself, so a
-- manual toggle with v is not undone by track changes
local hidden_by_script = false

local function sync_sub_visibility()
    local audio_lang, sub_lang
    local tracks_count = mp.get_property_number("track-list/count", 0)

    for i = 0, tracks_count - 1 do
        local selected = mp.get_property(string.format("track-list/%d/selected", i))
        if selected == "yes" then
            local track_type = mp.get_property(string.format("track-list/%d/type", i))
            local track_lang = mp.get_property(string.format("track-list/%d/lang", i))

            if track_type == "audio" then
                audio_lang = track_lang
            elseif track_type == "sub" then
                sub_lang = track_lang
            end
        end
    end

    if audio_lang and sub_lang and audio_lang == sub_lang then
        mp.set_property_bool("sub-visibility", false)
        hidden_by_script = true
    elseif hidden_by_script then
        mp.set_property_bool("sub-visibility", true)
        hidden_by_script = false
    end
end

mp.observe_property("track-list", "native", sync_sub_visibility)
