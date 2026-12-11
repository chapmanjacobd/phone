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
        echo 10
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

            if test "$connected" != "$key"
                set --local current (__bt_volume_media_volume)
                if not __bt_volume_is_integer "$current"
                    echo "bt.volume: could not read the media volume" >&2
                    return 1
                end

                if test -z "$connected"
                    __bt_volume_write $state_file speaker $current
                    or return 1
                end

                # Mark the transition before muting so an interrupted run can
                # resume without overwriting the saved speaker level.
                __bt_volume_write $state_file phase connecting string
                or return 1
                __bt_volume_write $state_file connected $key string
                or return 1
            end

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

            __bt_volume_wait_for_media equal 0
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
            echo $value
        case speaker
            __bt_volume_speaker_value $quiet_volume $default_volume
        case list
            if test -f $state_file
                jq --sort-keys 'del(.speaker, .connected, .phase)' $state_file
            else
                echo '{}'
            end
        case '*'
            echo "usage: bt.volume get <device> | set <device> <0-$max_volume> | connect <device> [class] | disconnect <device> | morning | speaker | list" >&2
            return 2
    end
end
