"""Counting and cutting in bytes (del_fi/core/formatter.py)."""

import unittest

from del_fi.core.formatter import byte_len, chunk_text, truncate_at_sentence
from tests._support import function_suite


def test_byte_len_ascii():
    assert byte_len("hello") == 5


def test_byte_len_unicode():
    # ✓ is 3 bytes in UTF-8
    assert byte_len("✓") == 3


def test_byte_len_empty():
    assert byte_len("") == 0


# --- truncate_at_sentence ---


def test_truncate_fits():
    text = "Short text."
    assert truncate_at_sentence(text, 100) == text


def test_truncate_at_period():
    text = "First sentence. Second sentence. Third sentence."
    result = truncate_at_sentence(text, 30)
    assert result.endswith(".")
    assert byte_len(result) <= 30


def test_truncate_at_question_mark():
    text = "Is this a question? Yes it is."
    result = truncate_at_sentence(text, 25)
    assert result.endswith("?")
    assert byte_len(result) <= 25


def test_truncate_word_boundary_fallback():
    text = "No sentence endings here just words flowing on and on"
    result = truncate_at_sentence(text, 30)
    assert byte_len(result) <= 30
    assert not result.endswith(" ")  # shouldn't end with space


def test_truncate_preserves_content():
    text = "The answer is 42. More details follow."
    result = truncate_at_sentence(text, 20)
    assert "42" in result


# --- chunk_text ---


def test_chunk_fits_single():
    text = "Short message."
    chunks = chunk_text(text, 100)
    assert len(chunks) == 1
    assert chunks[0] == text


def test_chunk_splits():
    text = "First sentence. Second sentence. Third sentence. Fourth sentence."
    chunks = chunk_text(text, 40)
    assert len(chunks) > 1
    for chunk in chunks:
        assert byte_len(chunk) <= 40


def test_chunk_all_content_preserved():
    text = "Alpha. Bravo. Charlie. Delta. Echo. Foxtrot."
    chunks = chunk_text(text, 25)
    combined = " ".join(chunks)
    for word in ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot"]:
        assert word in combined


def load_tests(loader, standard_tests, pattern):
    return function_suite(globals(), standard_tests)

if __name__ == "__main__":
    unittest.main()
