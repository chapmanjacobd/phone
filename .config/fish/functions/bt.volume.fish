function __bt_volume_key --argument-names mac
    string upper -- (string replace -a '-' ':' -- $mac)
end

function __bt_volume_valid_key --argument-names key
    string match --quiet --regex '^[0-9A-F]{2}(:[0-9A-F]{2}){5}$' -- $key
end

function __bt_volume_is_integer --argument-names value
    string match --quiet --regex '^[0-9]+$' -- "$value"
end

function __bt_volume_read --argument-names state_file key
    test -f $state_file
    or return

    jq -r --arg key $key '.[$key] // empty' $state_file 2>/dev/null
end

function __bt_volume_has_value --argument-names state_file key
    __bt_volume_is_integer (__bt_volume_read $state_file $key)
end

function __bt_volume_is_audio_class --argument-names class
    if test -z "$class"
        return 0
    end
    # Tasker leaves an unset variable in place instead of replacing it.
    if string match --quiet -- '%*' -- $class
        return 0
    end
    if string match --quiet --ignore-case -- '*audio*' -- $class
        return 0
    end
    string match --quiet -- '1024' -- $class
    or string match --quiet --ignore-case -- '0x400' -- $class
end

function __bt_volume_write --argument-names state_file key value kind
    set --local state_dir (path dirname $state_file)
    mkdir -p $state_dir
    chmod 700 $state_dir

    begin
        flock -x -w 5 9
        or begin
            echo "bt.volume: could not lock $state_file" >&2
            return 1
        end

        set --local current '{}'
        if test -f $state_file
            set current (cat $state_file)
        end

        set --local temp_file (mktemp $state_dir/bt-volume.XXXXXX)
        if test "$kind" = string
            if not printf '%s' $current | jq --arg key $key --arg value $value '.[$key] = $value' >$temp_file
                rm -f $temp_file
                return 1
            end
        else if not printf '%s' $current | jq --arg key $key --argjson value $value '.[$key] = $value' >$temp_file
            rm -f $temp_file
            return 1
        end

        mv $temp_file $state_file
        chmod 600 $state_file
    end 9>$state_file.lock
end

function __bt_volume_is_quiet
    set --local hour (date +%H)
    set --local minute (date +%M)
    if set -q BT_VOLUME_HOUR
        set hour $BT_VOLUME_HOUR
        set minute 00
    end
    if set -q BT_VOLUME_MINUTE
        set minute $BT_VOLUME_MINUTE
    end

    set --local time (math "$hour * 100 + $minute")
    if test $time -ge 2220
        return 0
    end
    test $time -lt 700
end

function __bt_volume_effective --argument-names state_file key default_volume quiet_volume max_volume
    set --local value (__bt_volume_read $state_file $key)
    if not __bt_volume_is_integer "$value"
        set value $default_volume
    end
    if test $value -gt $max_volume
        set value $max_volume
    end

    if __bt_volume_is_quiet; and test $value -gt $quiet_volume
        set value $quiet_volume
    end
    echo $value
end

function __bt_volume_speaker_value --argument-names quiet_volume default_volume
    if __bt_volume_is_quiet
        echo $quiet_volume
    else
        echo $default_volume
    end
end

function __bt_volume_media_volume
    termux-volume 2>/dev/null | jq -r '.[] | select(.stream == "music") | .volume' 2>/dev/null
end

function __bt_volume_media_set --argument-names value
    termux-volume music $value >/dev/null 2>&1
end

function __bt_volume_notification_volume
    env BT_VOLUME_READ_NOTIFICATION=1 termux-volume 2>/dev/null | jq -r '.[] | select(.stream == "notification") | .volume' 2>/dev/null
end

function __bt_volume_notification_set --argument-names value
    termux-volume notification $value >/dev/null 2>&1
end

function __bt_volume_notification_target --argument-names media_value
    set --local value (math "round($media_value * 0.75)")
    if test $value -gt 15
        set value 15
    end
    echo $value
end

function __bt_volume_audio_field --argument-names field stream_name
    command -sq dumpsys
    or return 1

    set --local stream MUSIC
    if test -n "$stream_name"
        set stream (string upper -- $stream_name)
    end

    set --local dumpsys_command dumpsys
    if test "$stream" = NOTIFICATION
        set dumpsys_command env BT_VOLUME_READ_NOTIFICATION=1 dumpsys
    end

    $dumpsys_command audio 2>/dev/null | awk -v field="$field" -v stream="$stream" '
        BEGIN {
            target = "^- STREAM_" stream "[ :(]"
            end_target = "^- STREAM_"
            if (stream == "NOTIFICATION") {
                target = "^- VOLUME GROUP AUDIO_STREAM_NOTIFICATION:"
                end_target = "^- VOLUME GROUP"
            }
        }
        $0 ~ target {
            in_stream = 1
            next
        }
        in_stream && $0 ~ end_target {
            exit
        }
        in_stream {
            line = $0
            sub(/^[ \t]+/, "", line)
            prefix = field ":"
            if (index(line, prefix) == 1) {
                sub(/^[^:]+:[ \t]*/, "", line)
                print line
                exit
            }
        }
    '
end

function __bt_volume_device_volume --argument-names device stream_name
    set --local current (__bt_volume_audio_field Current $stream_name)
    test -n "$current"
    or return 1

    printf '%s\n' $current | awk -v device="$device" '
        {
            count = split($0, parts, ", ")
            needle = " (" device "): "
            for (i = 1; i <= count; i++) {
                position = index(parts[i], needle)
                if (position > 0) {
                    print substr(parts[i], position + length(needle))
                    exit
                }
            }
        }
    '
end

function __bt_volume_audio_info_route
    command -sq termux-audio-info
    or return 1

    set --local route (termux-audio-info 2>/dev/null | jq -r 'if .BLUETOOTH_A2DP_IS_ON == true then "bluetooth" elif .BLUETOOTH_A2DP_IS_ON == false then "local" else empty end' 2>/dev/null | head -n 1)
    if test "$route" = bluetooth; or test "$route" = local
        echo $route
        return 0
    end
    return 1
end

function __bt_volume_audio_route
    set --local devices (__bt_volume_audio_field Devices)
    if test -n "$devices"
        if string match --quiet --regex '(^|[,( ])(bt_|ble_)[a-z0-9_]+\(' -- "$devices"
            echo bluetooth
        else
            echo local
        end
        return 0
    end

    set --local route (__bt_volume_audio_info_route)
    if test -n "$route"
        echo $route
    else
        echo unknown
    end
end

function __bt_volume_wait_for_route --argument-names target
    set --local interval (__bt_volume_poll_interval)
    set --local attempts (__bt_volume_poll_attempts)
    for attempt in (seq $attempts)
        if test (__bt_volume_audio_route) = $target
            return 0
        end

        if test $attempt -lt $attempts
            sleep $interval
        end
    end
    return 1
end

function __bt_volume_poll_interval
    if set -q BT_VOLUME_POLL_INTERVAL
        echo $BT_VOLUME_POLL_INTERVAL
    else
        echo 0.5
    end
end

function __bt_volume_poll_attempts
    if set -q BT_VOLUME_POLL_ATTEMPTS
        echo $BT_VOLUME_POLL_ATTEMPTS
    else
        echo 20
    end
end

function __bt_volume_wait_for_media --argument-names comparison target
    set --local interval (__bt_volume_poll_interval)
    set --local attempts (__bt_volume_poll_attempts)
    for attempt in (seq $attempts)
        set --local current (__bt_volume_media_volume)
        switch $comparison
            case above
                if __bt_volume_is_integer "$current"; and test $current -gt $target
                    return 0
                end
            case equal
                if test "$current" = "$target"
                    return 0
                end
        end

        if test $attempt -lt $attempts
            sleep $interval
        end
    end
    return 1
end

function bt.volume --description 'Remember and restore media volume per Bluetooth device'
    set --local state_dir $HOME/.local/state/tasker
    if set -q XDG_STATE_HOME
        set state_dir $XDG_STATE_HOME/tasker
    end
    set --local state_file $state_dir/bt-volume.json
    set --local default_volume 12
    set --local quiet_volume 5
    set --local max_volume 30
    set --local default_notification_volume 3

    set --local command $argv[1]
    set --erase argv[1]

    switch $command
        case get
            set --local key (__bt_volume_key $argv[1])
            if not __bt_volume_valid_key $key
                echo "bt.volume: invalid Bluetooth address: $argv[1]" >&2
                return 1
            end
            __bt_volume_effective $state_file $key $default_volume $quiet_volume $max_volume
        case set
            set --local key (__bt_volume_key $argv[1])
            if not __bt_volume_valid_key $key
                echo "bt.volume: invalid Bluetooth address: $argv[1]" >&2
                return 1
            end
            set --local value $argv[2]
            if not __bt_volume_is_integer "$value"
                echo "bt.volume: volume must be an integer" >&2
                return 1
            end
            if test $value -gt $max_volume
                set value $max_volume
            end
            __bt_volume_write $state_file $key $value
        case connect
            set --local key (__bt_volume_key $argv[1])
            if not __bt_volume_valid_key $key
                echo "bt.volume: invalid Bluetooth address: $argv[1]" >&2
                return 1
            end
            set --local class $argv[2]
            set --local connected (__bt_volume_read $state_file connected)
            set --local phase (__bt_volume_read $state_file phase)

            if test "$connected" = "$key"
                if test "$phase" = connected
                    return 0
                end
            else if not __bt_volume_is_audio_class "$class"; and not __bt_volume_has_value $state_file $key
                return 0
            end

            set --local value (__bt_volume_effective $state_file $key $default_volume $quiet_volume $max_volume)
            set --local route (__bt_volume_audio_route)

            if test "$connected" != "$key"
                if test -z "$connected"
                    set --local speaker (__bt_volume_device_volume speaker)
                    if not __bt_volume_is_integer "$speaker"
                        if test "$route" = bluetooth
                            set speaker (__bt_volume_read $state_file speaker)
                            if not __bt_volume_is_integer "$speaker"
                                set speaker (__bt_volume_speaker_value $quiet_volume $default_volume)
                            end
                        else
                            set speaker (__bt_volume_media_volume)
                        end
                    end
                    if not __bt_volume_is_integer "$speaker"
                        echo "bt.volume: could not read the speaker volume" >&2
                        return 1
                    end

                    __bt_volume_write $state_file speaker $speaker
                    or return 1

                    set --local notification_speaker (__bt_volume_device_volume speaker notification)
                    if not __bt_volume_is_integer "$notification_speaker"
                        if test "$route" = bluetooth
                            set notification_speaker (__bt_volume_read $state_file notification_speaker)
                            if not __bt_volume_is_integer "$notification_speaker"
                                set notification_speaker $default_notification_volume
                            end
                        else
                            set notification_speaker (__bt_volume_notification_volume)
                        end
                    end
                    if not __bt_volume_is_integer "$notification_speaker"
                        echo "bt.volume: could not read the speaker notification volume" >&2
                        return 1
                    end

                    __bt_volume_write $state_file notification_speaker $notification_speaker
                    or return 1
                end

                # Mark the transition before touching volume so an interrupted
                # run can resume without overwriting the saved speaker level.
                __bt_volume_write $state_file phase connecting string
                or return 1
                __bt_volume_write $state_file connected $key string
                or return 1
            end

            switch $route
                case bluetooth
                    __bt_volume_media_set $value
                    or begin
                        echo "bt.volume: could not restore the media volume" >&2
                        return 1
                    end
                case local
                    __bt_volume_media_set 0
                    or begin
                        echo "bt.volume: could not mute the media volume" >&2
                        return 1
                    end

                    __bt_volume_wait_for_route bluetooth
                    __bt_volume_media_set $value
                    or begin
                        echo "bt.volume: could not restore the media volume" >&2
                        return 1
                    end
                case '*'
                    if test $value -gt 0
                        __bt_volume_media_set 0
                        or begin
                            echo "bt.volume: could not mute the media volume" >&2
                            return 1
                        end

                        __bt_volume_wait_for_media above 0
                        __bt_volume_media_set $value
                        or begin
                            echo "bt.volume: could not restore the media volume" >&2
                            return 1
                        end
                    else
                        __bt_volume_media_set 0
                        or begin
                            echo "bt.volume: could not mute the media volume" >&2
                            return 1
                        end
                    end

                    set --local notification_value (__bt_volume_notification_target $value)
                    __bt_volume_notification_set $notification_value
                    or begin
                        echo "bt.volume: could not set the notification volume" >&2
                        return 1
                    end
            end

            __bt_volume_write $state_file phase connected string
        case disconnect
            set --local key (__bt_volume_key $argv[1])
            if not __bt_volume_valid_key $key
                echo "bt.volume: invalid Bluetooth address: $argv[1]" >&2
                return 1
            end

            set --local connected (__bt_volume_read $state_file connected)
            if test -z "$connected"; or test "$connected" != "$key"
                return 0
            end

            set --local phase (__bt_volume_read $state_file phase)
            set --local route (__bt_volume_audio_route)
            if test "$route" != local
                set --local current (__bt_volume_media_volume)
                if not __bt_volume_is_integer "$current"
                    echo "bt.volume: could not read the media volume" >&2
                    return 1
                end

                # If the route already switched, a zero reading is the speaker,
                # not the headset the user just stopped using. Keep the old value.
                if test "$phase" != connecting; and test $current -gt 0
                    __bt_volume_write $state_file $key $current
                    or return 1
                end
            end

            switch $route
                case bluetooth
                    __bt_volume_wait_for_route local
                case unknown
                    __bt_volume_wait_for_media equal 0
            end
            set --local value (__bt_volume_read $state_file speaker)
            if not __bt_volume_is_integer "$value"
                set value (__bt_volume_speaker_value $quiet_volume $default_volume)
            end
            if test $value -gt $max_volume
                set value $max_volume
            end
            if __bt_volume_is_quiet; and test $value -gt $quiet_volume
                set value $quiet_volume
            end

            __bt_volume_media_set $value
            or begin
                echo "bt.volume: could not restore the speaker volume" >&2
                return 1
            end

            set --local notification_value (__bt_volume_read $state_file notification_speaker)
            if not __bt_volume_is_integer "$notification_value"
                set notification_value (__bt_volume_notification_volume)
            end
            if not __bt_volume_is_integer "$notification_value"
                echo "bt.volume: could not read the speaker notification volume" >&2
                return 1
            end

            __bt_volume_notification_set $notification_value
            or begin
                echo "bt.volume: could not restore the speaker notification volume" >&2
                return 1
            end

            __bt_volume_write $state_file connected '' string
            or return 1
            __bt_volume_write $state_file phase '' string
        case morning
            set --local connected (__bt_volume_read $state_file connected)
            set --local phase (__bt_volume_read $state_file phase)
            set --local value $quiet_volume
            if test -n "$connected"; and test "$phase" != connecting
                set value (__bt_volume_effective $state_file $connected $default_volume $quiet_volume $max_volume)
            end

            __bt_volume_media_set $value
            or begin
                echo "bt.volume: could not set the morning volume" >&2
                return 1
            end
            if test -n "$connected"; and test "$phase" != connecting
                set --local notification_value (__bt_volume_notification_target $value)
                __bt_volume_notification_set $notification_value
                or begin
                    echo "bt.volume: could not set the morning notification volume" >&2
                    return 1
                end
            end
            echo $value
        case speaker
            __bt_volume_speaker_value $quiet_volume $default_volume
        case list
            if test -f $state_file
                jq --sort-keys 'del(.speaker, .notification_speaker, .connected, .phase)' $state_file
            else
                echo '{}'
            end
        case '*'
            echo "usage: bt.volume get <device> | set <device> <0-$max_volume> | connect <device> [class] | disconnect <device> | morning | speaker | list" >&2
            return 2
    end
end
