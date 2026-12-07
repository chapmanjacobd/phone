# Tests for dictionary. Run with: fishtape ~/.config/fish/tests/dictionary.fish

function dictionary_contains --argument-names needle
    set -l lines
    while read -l line
        set -a lines $line
    end
    if string match -q -- "*$needle*" $lines
        echo yes
    else
        echo no
    end
end

@test "prints a definition for thorough" (dictionary thorough | dictionary_contains 'painstakingly careful and accurate') = yes
@test "resolves the plural dogs to dog" (dictionary dogs | dictionary_contains 'dog - noun') = yes
@test "keeps the noun and verb senses of run" (dictionary run | dictionary_contains 'run - verb') = yes
@test "is case-insensitive" (dictionary THOROUGH | dictionary_contains 'thorough - adjective') = yes
@test "accepts a multiword lemma" (dictionary run into | dictionary_contains 'run into - verb') = yes
@test "suggests a spelling for thourough" (dictionary thourough | dictionary_contains 'thorough') = yes
@test "reports a real word that WordNet lacks" (dictionary no-thoroughfare) = 'no-thoroughfare - no WordNet entry'
@test "prints nothing when a word is unknown and no suggestion exists" -z (dictionary zzqqxx 2>/dev/null)
@test "fails on an unknown word" (dictionary zzqqxx 2>/dev/null; echo $status) = 1
@test "names the unknown word on stderr" (dictionary zzqqxx 2>&1) = 'zzqqxx - no such word'
