function android.snapshot --description 'Capture safe Android config into android/tracked'
    set --local root (path resolve (status dirname)/../../..)
    python3 $root/android/snapshot.py $argv
    or return
    git -C $root status --short -- android/tracked
end
