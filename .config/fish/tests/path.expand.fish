# Tests for path.expand.token. Run with:
# fishtape ~/.config/fish/tests/path.expand.fish
#
# path.expand.token BUFFER CURSOR BASE HOME prints the 0-based offset where the
# dot token starts and the directory to insert, separated by a newline. CURSOR
# is 0-based; BASE and HOME stand in for $PWD and $HOME.

@test "dot is the base directory with a trailing slash" (path.expand.token -- 'cd .' 4 /home/xk/proj /home/xk | string join '|') = '3|~/proj/'
@test "dot outside home stays absolute" (path.expand.token -- 'cd .' 4 /tmp /home/xk | string join '|') = '3|/tmp/'
@test "dot at the root" (path.expand.token -- 'cd .' 4 / /home/xk | string join '|') = '3|/'
@test "two dots go to the parent" (path.expand.token -- 'cd ..' 5 /home/xk/proj /home/xk | string join '|') = '3|~/'
@test "three dots go up twice" (path.expand.token -- 'cd ...' 6 /home/xk/a/b /home/xk | string join '|') = '3|~/'
@test "four dots go up three times" (path.expand.token -- 'cd ....' 7 /home/xk/a/b/c /home/xk | string join '|') = '3|~/'
@test "dots stop at the root" (path.expand.token -- 'cd ...' 6 /a/b /home/xk | string join '|') = '3|/'
@test "dot expands at the start of the buffer" (path.expand.token -- '.' 1 /home/xk /home/xk | string join '|') = '0|~/'
@test "dot expands with text after the cursor" (path.expand.token -- 'cd .foo' 4 /home/xk/proj /home/xk | string join '|') = '3|~/proj/'
@test "existing slash is not doubled" (path.expand.token -- 'cd ./src' 4 /home/xk /home/xk | string join '|') = '3|~'
@test "dot in the middle of a word does not expand" -z (path.expand.token -- 'cd foo.' 7 /home/xk /home/xk)
@test "quoted dot does not expand" -z (path.expand.token -- 'cd "."' 4 /home/xk /home/xk)
@test "cursor after the token does not expand" -z (path.expand.token -- 'cd . ' 5 /home/xk /home/xk)
@test "a similar home prefix is not shortened" (path.expand.token -- 'cd .' 4 /home/xky /home/xk | string join '|') = '3|/home/xky/'
@test "no home leaves the path absolute" (path.expand.token -- 'cd .' 4 /tmp '' | string join '|') = '3|/tmp/'
