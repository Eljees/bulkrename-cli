import pytest

from bulkrename_cli.rules import Rules, split_name


@pytest.mark.parametrize(
    "name, parts",
    [
        ("photo.jpg", ("photo", ".jpg")),
        ("archive.tar.gz", ("archive.tar", ".gz")),
        ("README", ("README", "")),
        (".bashrc", (".bashrc", "")),
        (".config.json", (".config", ".json")),
        ("odd.", ("odd.", "")),
    ],
)
def test_split_name(name, parts):
    assert split_name(name) == parts


@pytest.mark.parametrize(
    "rules, before, after",
    [
        ({"find": r"IMG_(\d+)", "replace": r"photo-\1"}, "IMG_12.jpg", "photo-12.jpg"),
        ({"find": " copy"}, "a copy.txt", "a.txt"),
        ({"find": "img", "replace": "x", "ignore_case": True}, "IMG.jpg", "x.jpg"),
        ({"find": "(1)", "replace": "[one]", "literal": True}, "a(1).txt", "a[one].txt"),
        ({"find": "a", "replace": r"\1", "literal": True}, "a.txt", r"\1.txt"),
        ({"find": ".*", "replace": "new"}, "old.txt", "new.txt"),
        ({"find": "txt", "replace": "md"}, "txt.txt", "md.txt"),
        ({"find": "txt$", "replace": "md", "include_extension": True}, "a.txt", "a.md"),
        ({"prefix": "2026_", "suffix": "_final"}, "a.txt", "2026_a_final.txt"),
        ({"case": "lower"}, "ABC.TXT", "abc.TXT"),
        ({"case": "lower", "include_extension": True}, "ABC.TXT", "abc.txt"),
        ({"case": "upper"}, "abc.txt", "ABC.txt"),
        ({"case": "title"}, "don't look_back.txt", "Don't Look_Back.txt"),
        ({"case": "snake"}, "My  Holiday - Photo.jpg", "my_holiday_photo.jpg"),
        ({"case": "kebab"}, "My_Holiday Photo.jpg", "my-holiday-photo.jpg"),
        ({"find": "b", "replace": "c", "case": "upper", "prefix": "x"}, "ab.txt", "xAC.txt"),
    ],
)
def test_apply(rules, before, after):
    assert Rules(**rules).apply(before, 0) == after


def test_numbering():
    rules = Rules(name="trip_{n}", start=8, step=2, pad=3)
    assert [rules.apply("a.jpg", i) for i in range(3)] == [
        "trip_008.jpg", "trip_010.jpg", "trip_012.jpg",
    ]


def test_number_directly_after_a_group():
    assert Rules(find="(x)", replace=r"\1{n}").apply("x.txt", 0) == "x1.txt"


def test_placeholder_text_from_a_file_name_is_not_expanded():
    assert Rules(find="(.+)", replace=r"{n}-\1").apply("a{n}.txt", 0) == "1-a{n}.txt"


@pytest.mark.parametrize(
    "rules, message",
    [
        ({}, "nothing to do"),
        ({"replace": "x"}, "needs --find"),
        ({"find": ""}, "cannot be empty"),
        ({"find": "("}, "invalid regular expression"),
        ({"prefix": "a", "pad": 0}, "--pad"),
    ],
)
def test_invalid_rules(rules, message):
    with pytest.raises(ValueError, match=message):
        Rules(**rules)


def test_unknown_group():
    with pytest.raises(ValueError, match="invalid replacement"):
        Rules(find="a", replace=r"\2").apply("a.txt", 0)
