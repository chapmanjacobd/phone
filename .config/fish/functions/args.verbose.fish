# Defined interactively
function args.verbose
    enumerate $argv | string replace -- \t ': '
end
