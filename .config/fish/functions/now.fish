function now
    echo '{ "command": ["get_property", "path"] }' | socat - ~/../tmp/mpv_socket | jq -r .data
end
