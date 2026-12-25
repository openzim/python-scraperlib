"""Tools to work with HTML contents"""

import pathlib
from typing import BinaryIO, TextIO

from bs4 import BeautifulSoup, element

from zimscraperlib.types import ARTICLE_MIME


def _read_html_file(fpath: pathlib.Path) -> str | bytes:
    """Content of an HTML file, decoded if it is UTF-8

    Raw bytes are returned otherwise, so that BeautifulSoup finds out the encoding
    (byte order mark, <meta charset>, …)"""
    try:
        return fpath.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return fpath.read_bytes()


def find_title_in(
    content: str | bytes | BinaryIO | TextIO, mime_type: str | None
) -> str:
    """Extracted title from HTML content

    blank on failure to extract and non-HTML files"""
    if mime_type != ARTICLE_MIME:
        return ""
    title_tag = BeautifulSoup(content, "lxml").find("title")
    return title_tag.text if title_tag else ""


def find_title_in_file(fpath: pathlib.Path, mime_type: str | None) -> str:
    """Extracted title from an HTML file"""
    # do not read other files, they might be big
    if mime_type != ARTICLE_MIME:
        return ""
    try:
        return find_title_in(_read_html_file(fpath), mime_type)
    except Exception:
        return ""


def find_language_in(content: str | bytes | BinaryIO | TextIO, mime_type: str) -> str:
    """Extracted language from HTML content

    blank on failure to extract and non-HTML files"""
    if mime_type != ARTICLE_MIME:
        return ""
    mapping = {"html": ["lang", "xml:lang"], "body": ["lang"], "meta": ["content"]}
    soup = BeautifulSoup(content, "lxml")
    for nodename, keylist in mapping.items():
        for key in keylist:
            # all nodes, not only the first: the content-language <meta> is
            # often not the first one (e.g. after <meta charset>)
            for node in soup.find_all(nodename):
                if not isinstance(
                    node,
                    element.Tag,  # pyright:ignore[reportUnnecessaryIsInstance]
                ) or not node.has_attr(key):
                    continue
                if (
                    nodename == "meta"
                    and not node.attrs.get("http-equiv", "").lower()  # pyright:ignore[reportUnknownMemberType, reportAttributeAccessIssue]
                    == "content-language"
                ):
                    continue
                return node.attrs[key]  # pyright:ignore[reportReturnType]
    return ""


def find_language_in_file(fpath: pathlib.Path, mime_type: str) -> str:
    """Extracted language from an HTML file"""
    # do not read other files, they might be big
    if mime_type != ARTICLE_MIME:
        return ""
    try:
        return find_language_in(_read_html_file(fpath), mime_type)
    except Exception:
        return ""
