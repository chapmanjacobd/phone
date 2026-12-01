function __bt_volume_key --argument-names mac
    string upper -- (string replace -a '-' ':' -- $mac)
end

function __bt_volume_valid_key --argument-names key
    string match --quiet --regex '^[0-9A-F]{2}(:[0-9A-F]{2}){5}$' -- $key
end

function __bt_volume_read --argument-names state_file key
    test -f $state_file
    or return

    jq -r --arg key $key '.[$key] // empty' $state_file 2>/dev/null
end

function __bt_volume_write --argument-names state_file key value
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
        if not printf '%s' $current | jq --arg key $key --argjson value $value '.[$key] = $value' >$temp_file
            rm -f $temp_file
            return 1
        end

        mv $temp_file $state_file
        chmod 600 $state_file
    end 9>$state_file.lock
end

function __bt_volume_is_quiet
    set --local hour (date +%H)
    if set -q BT_VOLUME_HOUR
        set hour $BT_VOLUME_HOUR
    end

    if test $hour -ge 23
        return 0
    end
    test $hour -lt 7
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
            set --local value (__bt_volume_read $state_file $key)
            if not string match --quiet --regex '^[0-9]+$' -- "$value"
                set value $default_volume
            end
            if test $value -gt $max_volume
                set value $max_volume
            end

            if __bt_volume_is_quiet; and test $value -gt $quiet_volume
                set value $quiet_volume
            end
            echo $value
        case set
            set --local key (__bt_volume_key $argv[1])
            if not __bt_volume_valid_key $key
                echo "bt.volume: invalid Bluetooth address: $argv[1]" >&2
                return 1
            end
            set --local value $argv[2]
            if not string match --quiet --regex '^[0-9]+$' -- $value
                echo "bt.volume: volume must be an integer" >&2
                return 1
            end
            if test $value -gt $max_volume
                set value $max_volume
            end
            __bt_volume_write $state_file $key $value
        case speaker
            if __bt_volume_is_quiet
                echo $quiet_volume
            else
                echo $default_volume
            end
        case list
            if test -f $state_file
                jq --sort-keys . $state_file
            else
                echo '{}'
            end
        case '*'
            echo "usage: bt.volume get <device> | set <device> <0-$max_volume> | speaker | list" >&2
            return 2
    end
end
