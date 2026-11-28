from voicetranslate.stabilizer import (
    TranscriptStabilizer,
    common_word_prefix,
    remove_repeated_boundary,
)


def test_common_word_prefix_uses_complete_words() -> None:
    assert common_word_prefix("hello brave world", "hello bright world") == "hello"
    assert common_word_prefix("こんにちは世界", "こんにちは世界です") == "こんにちは世界"


def test_stabilizer_marks_repeated_prefix_as_stable() -> None:
    stabilizer = TranscriptStabilizer()

    first = stabilizer.update("hello brave new")
    second = stabilizer.update("hello brave new world")

    assert first.stable == ""
    assert first.unstable == "hello brave new"
    assert second.stable == "hello brave new"
    assert second.unstable == "world"


def test_stabilizer_does_not_regress_committed_text() -> None:
    stabilizer = TranscriptStabilizer()
    stabilizer.update("one two three")
    stabilizer.update("one two three four")

    result = stabilizer.update("one two three five")

    assert result.stable == "one two three"
    assert result.unstable == "five"


def test_stabilizer_supports_languages_without_spaces() -> None:
    stabilizer = TranscriptStabilizer()
    stabilizer.update("今日は晴れ")

    result = stabilizer.update("今日は晴れです")

    assert result.stable == "今日は晴れ"
    assert result.unstable == "です"


def test_finalize_uses_latest_hypothesis_and_resets() -> None:
    stabilizer = TranscriptStabilizer()
    stabilizer.update("the quick")

    assert stabilizer.finalize("the quick fox") == "the quick fox"
    assert stabilizer.update("next sentence").stable == ""


def test_repeated_audio_boundary_text_is_removed() -> None:
    assert remove_repeated_boundary(
        "hello from the local computer",
        "local computer and welcome back",
    ) == "and welcome back"
    assert remove_repeated_boundary("これは境界です", "界です次の文") == "次の文"
