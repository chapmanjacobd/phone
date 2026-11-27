# Tests for battery.percent.parse. Run with: fishtape ~/.config/fish/tests/battery.percent.parse.fish

@test "extracts the percentage" (echo '{"percentage": 92, "level": 92}' | battery.percent.parse) = 92
@test "accepts no space after the colon" (echo '{"percentage":7}' | battery.percent.parse) = 7
@test "finds the percentage in multi-line JSON" (printf '%s\n' '{' '  "percentage": 41,' '  "level": 41' '}' | battery.percent.parse) = 41
@test "ignores the level field" (echo '{"level": 41}' | battery.percent.parse) -z
@test "prints nothing for empty input" -z (echo | battery.percent.parse)
