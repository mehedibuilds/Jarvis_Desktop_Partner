import pytest

from brain.wake import find_name


@pytest.mark.parametrize("text,called,rest", [
    ("Jarvis open chrome", True, "open chrome"),
    ("open chrome jarvis", True, "open chrome"),
    ("Hey Jarvis, what time is it", True, "what time is it"),
    ("জার্ভিস ক্রোম খোলো", True, "ক্রোম খোলো"),
    ("ক্রোম খোলো জারভিস", True, "ক্রোম খোলো"),
    ("জার ভিস ভলিউম বাড়াও", True, "ভলিউম বাড়াও"),
    ("hey jarvis.", True, ""),
    ("জারভিস", True, ""),
    ("Travis open chrome", False, "Travis open chrome"),
    ("I like Harvard", False, "I like Harvard"),
    ("ki korcho ki khaiso", False, "ki korcho ki khaiso"),
])
def test_find_name(text, called, rest):
    assert find_name(text) == (called, rest)


def test_spelled_out_name_counts():
    from brain.wake import find_name
    assert find_name("J.A.R.B.I.S open chrome") == (True, "open chrome")
    assert find_name("Hey J.A.R.V.I.S. what time is it") == (True, "what time is it")
    assert find_name("j a r v i s, volume 30") == (True, "volume 30")
    assert find_name("জে এ আর ভি আই এস ক্রোম খোলো") == (True, "ক্রোম খোলো")


def test_spelled_letters_that_are_not_the_name_do_not_wake():
    from brain.wake import find_name
    assert find_name("the U.S.A. is big")[0] is False
    assert find_name("I ate a b c d e") == (False, "I ate a b c d e")
