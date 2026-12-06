# Tests for folders.empty.delete. Run with: fishtape ~/.config/fish/tests/folders.empty.delete.fish

function folders_empty_delete_tree
    find $argv[1] -type d | string replace -a -- $argv[1] . | sort | string join ' '
end

function folders_empty_delete_case
    set -l dir (mktemp -d)
    mkdir -p $dir/empty $dir/kept/nested-empty
    touch $dir/kept/file
    folders.empty.delete $dir
    set -l result (folders_empty_delete_tree $dir)
    rm -rf $dir
    echo $result
end

@test "deletes empty directories under the given directory" (folders_empty_delete_case) = '. ./kept'

function folders_empty_delete_cwd_case
    set -l dir (mktemp -d)
    set -l old $PWD
    mkdir -p $dir/empty $dir/kept
    touch $dir/kept/file
    cd $dir
    folders.empty.delete
    set -l result (find . -type d | sort | string join ' ')
    cd $old
    rm -rf $dir
    echo $result
end

@test "deletes empty directories in the current directory by default" (folders_empty_delete_cwd_case) = '. ./kept'
