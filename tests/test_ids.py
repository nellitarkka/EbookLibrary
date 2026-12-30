from shelf.ids import classify, isbn10_to_13, is_valid_isbn10, is_valid_isbn13, normalize_isbn


def test_isbn10_validation_and_conversion():
    assert is_valid_isbn10("0345339681")
    assert not is_valid_isbn10("0345339682")
    assert is_valid_isbn10("080442957X")
    assert isbn10_to_13("0345339681") == "9780345339683"


def test_normalize_handles_formatting():
    assert normalize_isbn("978-0-345-33968-3") == "9780345339683"
    assert normalize_isbn("ISBN 0-345-33968-1") == "9780345339683"
    assert normalize_isbn("9780345339684") is None
    assert normalize_isbn("") is None
    assert is_valid_isbn13("9780345339683")


def test_classify_prefers_isbn13_and_reports_status():
    assert classify("0345339681", "") == ("9780345339683", "valid10")
    assert classify("", "9780345339683") == ("9780345339683", "valid13")
    assert classify("123", "") == (None, "invalid")
    assert classify("", "") == (None, "missing")
