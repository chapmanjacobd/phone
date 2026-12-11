# Tests for cmdsub.locate. Run with:
# fishtape ~/.config/fish/tests/cmdsub.expand.fish
#
# cmdsub.locate BUFFER CURSOR prints "START END KIND QUOTED": 1-based indexes
# for the opening and closing characters, plain for (cmd) or dollar for $(cmd),
# and yes when the substitution is inside double quotes. CURSOR is 0-based.

@test "plain substitution ending at the cursor" (cmdsub.locate -- 'echo (pwd)' 10) = '6 10 plain no'
@test "plain substitution with the cursor inside" (cmdsub.locate -- 'echo (pwd)' 8) = '6 10 plain no'
@test "cursor before the substitution finds nothing" -z (cmdsub.locate -- 'echo (pwd)' 4)
@test "nested substitutions resolve to the innermost" (cmdsub.locate -- 'echo (a (b) c)' 10) = '9 11 plain no'
@test "nested substitutions resolve to the outer one outside the inner" (cmdsub.locate -- 'echo (a (b) c)' 7) = '6 14 plain no'
@test "picks the substitution ending at the cursor" (cmdsub.locate -- 'echo (pwd) (date)' 17) = '12 17 plain no'
@test "picks the earlier substitution when the cursor is in it" (cmdsub.locate -- 'echo (pwd) (date)' 8) = '6 10 plain no'
@test "dollar substitution" (cmdsub.locate -- 'echo $(pwd)' 11) = '6 11 dollar no'
@test "dollar substitution inside double quotes is quoted" (cmdsub.locate -- 'echo "$(pwd)"' 12) = '7 12 dollar yes'
@test "dollar substitution with the cursor inside its quotes" (cmdsub.locate -- 'echo "$(pwd)"' 9) = '7 12 dollar yes'
@test "plain parentheses inside double quotes are not a substitution" -z (cmdsub.locate -- 'echo "(pwd)"' 9)
@test "parentheses inside single quotes are not a substitution" -z (cmdsub.locate -- "echo '(pwd)'" 10)
@test "backslash-escaped parentheses are not a substitution" -z (cmdsub.locate -- 'echo \(pwd\)' 11)
@test "closing parenthesis inside single quotes does not close" (cmdsub.locate -- "echo (echo ')')" 15) = '6 15 plain no'
@test "closing parenthesis inside double quotes does not close" (cmdsub.locate -- 'echo (echo ")")' 15) = '6 15 plain no'
@test "nested dollar substitution inside a plain one" (cmdsub.locate -- 'echo (echo $(pwd))' 16) = '12 17 dollar no'
@test "outer plain substitution outside the nested dollar one" (cmdsub.locate -- 'echo (echo $(pwd))' 11) = '6 18 plain no'
@test "quoted nested dollar substitution" (cmdsub.locate -- 'echo "$(echo "$(pwd)")"' 19) = '15 20 dollar yes'
@test "empty substitution" (cmdsub.locate -- 'echo ()' 7) = '6 7 plain no'
@test "lone closing parenthesis is not a substitution" -z (cmdsub.locate -- 'echo )' 6)
@test "unclosed substitution finds nothing" -z (cmdsub.locate -- 'echo (pwd' 9)
@test "dollar without a following parenthesis is not a substitution" -z (cmdsub.locate -- 'echo $x' 7)
set -l multiline (string join \n -- 'echo (echo a' 'b)' | string collect)
@test "multiline buffer" (cmdsub.locate -- $multiline 15) = '6 15 plain no'
@test "parentheses in a comment are not a substitution" -z (cmdsub.locate -- 'echo # (pwd)' 11)
@test "a comment ends at the newline" (cmdsub.locate -- (string join \n -- 'echo # (x)' '(pwd)' | string collect) 16) = '12 16 plain no'
@test "a hash inside a token does not start a comment" (cmdsub.locate -- 'echo foo#(pwd)' 14) = '10 14 plain no'
