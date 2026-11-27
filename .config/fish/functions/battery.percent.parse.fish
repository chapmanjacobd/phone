function battery.percent.parse --description 'Extract the percentage from termux-battery-status JSON'
    # `string` needs an external command in the pipeline to pick up function stdin.
    cat | string match -r '"percentage": *[0-9]+' | string replace -r '.*: *' ''
end
