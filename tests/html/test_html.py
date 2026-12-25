import pathlib

import pytest

from zimscraperlib.html import (
    find_language_in,
    find_language_in_file,
    find_title_in,
    find_title_in_file,
)


def test_find_title(
    tmp_path: pathlib.Path, html_page: str, html_page_without_title: str
):
    # find title in example HTML
    assert (
        find_title_in(html_page, "text/html")
        == "Kiwix lets you access free knowledge - even offline"
    )
    # make sure non-HTML returns no title
    assert find_title_in(html_page, "text/plain") == ""
    # make sure non-html, even if using html mime returns no title
    assert find_title_in("title: Kiwix", "text/html") == ""
    # make sure HTML without title returns no title
    assert find_title_in(html_page_without_title, "text/html") == ""

    # find title in local file
    fpath = tmp_path / "test.html"
    with open(fpath, "w") as fh:
        fh.write(html_page)
    assert (
        find_title_in_file(fpath, "text/html")
        == "Kiwix lets you access free knowledge - even offline"
    )
    # make sure non-HTML returns no title (from file)
    assert find_title_in_file(fpath, "text/plain") == ""
    # make sure incorrect filepath returns no title
    assert find_title_in_file(tmp_path / "nope", "text/html") == ""


def test_find_language(tmp_path: pathlib.Path, html_page: str):
    # find language in example HTML
    assert find_language_in(html_page, "text/html") == "en-US"
    # make sure non-HTML returns no language
    assert find_language_in(html_page, "text/plain") == ""
    # make sure non-html, even if using html mime returns no language
    assert find_language_in("lang: en-US", "text/html") == ""
    # make sure meta without http-equiv="content-language" returns no language
    assert (
        find_language_in(
            "<html><head><meta content='en-UK'></head><body></body></html>", "text/html"
        )
        == ""
    )

    # find language in local file
    fpath = tmp_path / "test.html"
    with open(fpath, "w") as fh:
        fh.write(html_page)
    assert find_language_in_file(fpath, "text/html") == "en-US"
    # make sure non-HTML returns no language (from file)
    assert find_language_in_file(fpath, "text/plain") == ""
    # make sure incorrect filepath returns no language
    assert find_language_in_file(tmp_path / "nope", "text/html") == ""


@pytest.mark.parametrize(
    "html_string, expected_language",
    [
        (
            (
                "<html lang='en-US' xml:lang='zh-CN'><head>"
                "<meta http-equiv='content-language' content='en-UK'></head>"
                "<body lang='hi-IN'></body></html>"
            ),
            "en-US",
        ),
        (
            (
                "<html xml:lang='en-US'><head>"
                "<meta http-equiv='content-language' content='en-UK'></head>"
                "<body lang='hi-IN'></body></html>"
            ),
            "en-US",
        ),
        (
            (
                "<html><head><meta http-equiv='content-language' content='en-UK'>"
                "</head><body lang='hi-IN'></body></html>"
            ),
            "hi-IN",
        ),
        (
            (
                "<html><head><meta http-equiv='content-language' content='en-UK'>"
                "</head><body></body></html>"
            ),
            "en-UK",
        ),
        (
            (
                "<html><head><meta charset='utf-8'>"
                "<meta http-equiv='content-language' content='en-UK'>"
                "</head><body></body></html>"
            ),
            "en-UK",
        ),
    ],
)
def test_find_language_order(html_string: str, expected_language: str):
    assert find_language_in(html_string, "text/html") == expected_language


@pytest.mark.parametrize(
    "encoding, declaration, title",
    [
        pytest.param("utf-8", '<meta charset="utf-8">', "Été à la mer", id="utf-8"),
        pytest.param("utf-8", "", "Été à la mer", id="utf-8-undeclared"),
        pytest.param(
            "utf-8",
            '<meta charset="iso-8859-1">',
            "Été à la mer",
            id="utf-8-wrongly-declared",
        ),
        pytest.param(
            "iso-8859-1", '<meta charset="iso-8859-1">', "Été à la mer", id="latin-1"
        ),
        pytest.param(
            "windows-1251",
            "<meta http-equiv='Content-Type' "
            "content='text/html; charset=windows-1251'>",
            "Привет",
            id="cyrillic-http-equiv",
        ),
        pytest.param("shift_jis", '<meta charset="shift_jis">', "日本語", id="sjis"),
        pytest.param("utf-16", "", "Été à la mer", id="utf-16-bom"),
    ],
)
def test_find_in_file_encodings(
    tmp_path: pathlib.Path, encoding: str, declaration: str, title: str
):
    fpath = tmp_path / "test.html"
    fpath.write_bytes(
        f"<html lang='fr'><head>{declaration}<title>{title}</title></head>"
        "<body></body></html>".encode(encoding)
    )
    assert find_title_in_file(fpath, "text/html") == title
    assert find_language_in_file(fpath, "text/html") == "fr"
