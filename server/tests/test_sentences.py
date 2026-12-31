"""Cutting the brain's streamed reply for the TTS (COCH-28)."""

from coachw.providers.sentences import FIRST_MIN_CHARS, MAX_CHARS, SentenceChunker


def stream(*tokens: str) -> list[str]:
    chunker = SentenceChunker()
    out: list[str] = []
    for token in tokens:
        out += chunker.push(token)
    return out + chunker.flush()


def test_the_first_piece_goes_at_a_comma_once_long_enough():
    chunker = SentenceChunker()
    assert chunker.push("好的，") == []  # too short to say on its own
    assert chunker.push("你现在配速五分半，") == []  # the comma may still be followed by more
    assert chunker.push("心") == ["好的，你现在配速五分半，"]
    assert len("好的，你现在配速五分半，") >= FIRST_MIN_CHARS


def test_after_the_first_piece_only_whole_sentences_go():
    chunker = SentenceChunker()
    assert chunker.push("你现在的配速是五分半，心率一百五，") == ["你现在的配速是五分半，"]
    assert chunker.push("保持") == []  # a comma no longer cuts
    assert chunker.push("住，肩膀放松。") == []
    assert chunker.push("下") == ["心率一百五，保持住，肩膀放松。"]
    assert chunker.flush() == ["下"]


def test_closing_marks_stay_with_their_sentence():
    assert stream("你说的是这个意思吗？！", "」好", "，那我们就这样慢慢跑。") == [
        "你说的是这个意思吗？！」",
        "好，那我们就这样慢慢跑。",
    ]
    assert stream("慢一点……", "再慢一点，这样就对了。") == ["慢一点……再慢一点，", "这样就对了。"]


def test_a_short_reply_is_said_whole_at_the_end():
    assert stream("好", "的") == ["好的"]
    assert stream("嗯。") == ["嗯。"]
    assert stream("") == [] and stream("  ", "\n") == []


def test_a_long_sentence_is_cut_at_its_last_pause_or_hard():
    pauses = "这一段" + "，".join(["我们保持现在的节奏"] * 8)
    pieces = stream(pauses)
    assert all(len(p) <= MAX_CHARS for p in pieces) and "".join(pieces) == pauses
    assert pieces[0].endswith("，") and pieces[1].endswith("，")
    no_pause = "啊" * (MAX_CHARS * 2 + 5)
    assert stream(no_pause) == ["啊" * MAX_CHARS, "啊" * MAX_CHARS, "啊" * 5]


def test_english_punctuation_and_newlines_count():
    assert stream("Nice pace, keep it up! ", "Next km now.") == [
        "Nice pace,",
        "keep it up!",
        "Next km now.",
    ]
    assert stream("第一句话已经说完了没有\n", "第二句") == ["第一句话已经说完了没有", "第二句"]
    # under the first piece's minimum, a pause is not yet a place to cut
    assert stream("太短了吧\n", "还要再长一点才行，好") == ["太短了吧\n还要再长一点才行，", "好"]


def test_leading_spaces_are_not_spoken():
    assert stream("   你好啊，今天我们跑五公里。", "好") == ["你好啊，今天我们跑五公里。", "好"]
