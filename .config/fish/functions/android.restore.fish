function android.restore --description 'Print or apply the tracked Android config'
    set --local root (path resolve (status dirname)/../../..)
    python3 $root/android/restore.py $argv
end
