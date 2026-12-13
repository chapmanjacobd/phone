# Tests for line. Run with: fishtape ~/.config/fish/tests/line.fish

set --global line_test_dir (mktemp -d)
printf 'alpha\nbeta\ngamma\n' >$line_test_dir/sample.txt
printf 'one\ntwo\n' >$line_test_dir/short.txt
printf solo >$line_test_dir/bare.txt
printf 'first\nsecond\nthird\n' >$line_test_dir/42
printf 'dash one\ndash two\n' >$line_test_dir/-dash.txt

@test "reads the requested line from a file" (line 2 $line_test_dir/sample.txt) = beta
@test "accepts the file before the line number" (line $line_test_dir/sample.txt 2) = beta
@test "reads the requested line from stdin" (printf 'alpha\nbeta\ngamma\n' | line 2) = beta
@test "reads stdin when the file is a dash" (printf 'alpha\nbeta\ngamma\n' | line 2 -) = beta
@test "prints the requested line from each file" (line 1 $line_test_dir/sample.txt $line_test_dir/short.txt | string join '|') = 'alpha|one'
@test "keeps a final line without a newline" (line 1 $line_test_dir/bare.txt) = solo
@test "prints nothing past the end of the file" -z (line 9 $line_test_dir/sample.txt)
@test "succeeds past the end of the file" (line 9 $line_test_dir/sample.txt; echo $status) = 0
@test "prints nothing when stdin is empty" -z (line 2 </dev/null)
@test "treats a bare number after -- as a file name" (cd $line_test_dir; and line 2 -- 42) = second
@test "reads a file whose name starts with a dash" (cd $line_test_dir; and line 2 -- -dash.txt) = 'dash two'

@test "reports a missing line number" (line $line_test_dir/sample.txt 2>/dev/null; echo $status) = 2
@test "explains a missing line number" (line $line_test_dir/sample.txt 2>&1 >/dev/null | string match -qr 'missing line number'; echo $status) = 0
@test "rejects a zero line number" (line 0 $line_test_dir/sample.txt 2>/dev/null; echo $status) = 2
@test "rejects a negative line number" (line -1 $line_test_dir/sample.txt 2>/dev/null; echo $status) = 2
@test "rejects more than one line number" (line 1 2 $line_test_dir/sample.txt 2>/dev/null; echo $status) = 2
@test "rejects an unknown option" (line --bogus 2>/dev/null; echo $status) = 2

@test "fails for a missing file" (line 1 $line_test_dir/nope 2>/dev/null; echo $status) = 1
@test "reports a missing file" (line 1 $line_test_dir/nope 2>&1 >/dev/null | string match -qr 'No such file'; echo $status) = 0
@test "fails for a directory" (line 1 $line_test_dir 2>/dev/null; echo $status) = 1

@test "prints usage for --help" (line --help | string match -qr '^Usage: line'; echo $status) = 0
@test "exits successfully for --help" (line --help >/dev/null; echo $status) = 0

rm -rf $line_test_dir
set --erase line_test_dir
