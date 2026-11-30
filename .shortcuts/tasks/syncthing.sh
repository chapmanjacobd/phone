#!/data/data/com.termux/files/usr/bin/env fish

#fd -d1 . ~/sdcard/Download/ -ePNG -eWEBP -x mv {} ~/.shortcuts/icons/
fd . ~/.shortcuts/icons/ -eWEBP -x fish -c "convert {} {.}.png && rm {}"

set minimumWidth 512
set minimumHeight 512
for f in ~/.shortcuts/icons/*.png
    set imageWidth (identify -format "%w" "$f")
    set imageHeight (identify -format "%h" "$f")

    if [ "$imageWidth" -gt "$minimumWidth" ] || [ "$imageHeight" -gt "$minimumHeight" ]
        then
        mogrify -resize ''"$minimumWidth"x"$minimumHeight"'' -gravity center -background transparent -extent 512x512 $f
    end
end

set INT /sdcard

# Leave camera bursts, screenshots, and downloads alone for two days so they
# finish writing and replicate before they are moved or transcoded.
set settleAge '2 days'
set settleAgeFd 2d

set imageExtensions jpg jpeg png webp heic heif avif gif tif tiff jxl
set fdImageExtensions
for ext in $imageExtensions
    set -a fdImageExtensions -e $ext
end

rm -rf $INT/Pictures/.thumbnails/
rm -rf $INT/Pictures/Instagram/
rm -rf $INT/Movies/Instagram/
rm -rf $INT/Movies/.thumbnails/
rm -rf $INT/Music/.thumbnails/

# Ensure the merge destination exists; otherwise merge-move short-circuits by
# renaming the whole source folder, which would bypass the age filter.
mkdir -p $INT/sync/image
lb folder merge move --move-modified-before $settleAge $INT/Pictures/ $INT/sync/image/
lb folder merge move --move-modified-before $settleAge $INT/DCIM/ $INT/sync/image/
lb folder merge move --move-modified-before $settleAge $INT/Android/media/com.whatsapp/WhatsApp/Media/ $INT/sync/image/

set imageRoot $INT/sync/image
fd $fdImageExtensions --type f --changed-before $settleAgeFd --print0 . $imageRoot \
    | xargs -0 -r exiftool -d "$imageRoot/%Y-%m-%d" \
        '-Directory<FileModifyDate' '-Directory<CreateDate' '-Directory<DateTimeOriginal'
fd $fdImageExtensions --type f --changed-before $settleAgeFd --print0 . $imageRoot \
    | xargs -0 -r lb shrink image -y

lb folder merge move $INT/AudioRecorder/ $INT/sync/audio/recordings/
lb folder merge move $INT/Music/Sound\ records/ $INT/sync/audio/recordings/

lb folder merge move $INT/Download/ $INT/sync/world/downloads/

find $INT/ -empty -type d -delete 2>/dev/null
mkdir -p $INT/Pictures/
mkdir -p $INT/Download/

find $INT/ -empty -type d -delete 2>/dev/null

# Scan only after files have reached their final paths. Scanning earlier leaves
# MediaStore rows pointing at the deleted .jpg originals, which galleries show
# as "unavailable media"; a recursive scan also removes those stale rows.
termux-media-scan -r $INT

if test -d ~/mc
    cd ~/mc; or exit 1
    git add .
    if not git diff --cached --quiet
        git commit -m wip; or exit 1
    end
    git pull; or exit 1
    git push; or exit 1
else
    echo "skip git: ~/mc is missing" >&2
end
