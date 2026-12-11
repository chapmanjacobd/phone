# Defined interactively
function file.handles.watch
    repeat.slowly eval 'file.handles | lines.column 1 | lines.sum.fish'
end
