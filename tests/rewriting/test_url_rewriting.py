from urllib.parse import unquote, urlsplit

import pytest

from zimscraperlib.rewriting.url_rewriting import (
    REPLAY_MARKER,
    ArticleUrlRewriter,
    HttpUrl,
    RewriteResult,
    ZimPath,
    _remove_dot_segments,  # pyright: ignore[reportPrivateUsage]
    _unquote_path,  # pyright: ignore[reportPrivateUsage]
    _urljoin,  # pyright: ignore[reportPrivateUsage]
)


class TestNormalize:
    @pytest.mark.parametrize(
        "url,zim_path",
        [
            ("https://exemple.com", "exemple.com/"),
            ("https://exemple.com/", "exemple.com/"),
            ("http://example.com/resource", "example.com/resource"),
            ("http://example.com/resource/", "example.com/resource/"),
            (
                "http://example.com/resource/folder/sub.txt",
                "example.com/resource/folder/sub.txt",
            ),
            (
                "http://example.com/resource/folder/sub",
                "example.com/resource/folder/sub",
            ),
            (
                "http://example.com/resource/folder/sub?foo=bar",
                "example.com/resource/folder/sub?foo=bar",
            ),
            (
                "http://example.com/resource/folder/sub?foo=bar#anchor1",
                "example.com/resource/folder/sub?foo=bar",
            ),
            ("http://example.com/resource/#anchor1", "example.com/resource/"),
            ("http://example.com/resource/?foo=bar", "example.com/resource/?foo=bar"),
            ("http://example.com#anchor1", "example.com/"),
            ("http://example.com?foo=bar#anchor1", "example.com/?foo=bar"),
            ("http://example.com/?foo=bar", "example.com/?foo=bar"),
            ("http://example.com/?foo=ba+r", "example.com/?foo=ba r"),
            (
                "http://example.com/?foo=ba r",
                "example.com/?foo=ba r",
            ),  # situation where the ` ` has not been properly escaped in document
            ("http://example.com/?foo=ba%2Br", "example.com/?foo=ba+r"),
            ("http://example.com/?foo=ba+%2B+r", "example.com/?foo=ba + r"),
            ("http://example.com/#anchor1", "example.com/"),
            (
                "http://example.com/some/path/http://example.com//some/path",
                "example.com/some/path/http://example.com//some/path",
            ),
            (
                "http://example.com/some/pa?th/http://example.com//some/path",
                "example.com/some/pa?th/http://example.com//some/path",
            ),
            (
                "http://example.com/so?me/pa?th/http://example.com//some/path",
                "example.com/so?me/pa?th/http://example.com//some/path",
            ),
            ("http://example.com/a///b", "example.com/a///b"),
            ("http://example.com/a//b?c=d//e", "example.com/a//b?c=d//e"),
            ("http://example.com/resource?", "example.com/resource"),
            ("http://example.com/resource#", "example.com/resource"),
            ("http://user@example.com/resource", "example.com/resource"),
            ("http://user:password@example.com/resource", "example.com/resource"),
            ("http://example.com:8080/resource", "example.com/resource"),
            (
                "http://foobargooglevideo.com/videoplayback?id=1576&key=value",
                "youtube.fuzzy.replayweb.page/videoplayback?id=1576",
            ),  # Fuzzy rule is applied in addition to path transformations
            ("https://xn--exmple-cva.com", "exémple.com/"),
            ("https://xn--exmple-cva.com/", "exémple.com/"),
            ("https://xn--exmple-cva.com/resource", "exémple.com/resource"),
            ("https://exémple.com/", "exémple.com/"),
            ("https://exémple.com/resource", "exémple.com/resource"),
            # host_ip is an invalid hostname according to spec
            ("https://host_ip/", "host_ip/"),
            ("https://host_ip/resource", "host_ip/resource"),
            ("https://192.168.1.1/", "192.168.1.1/"),
            ("https://192.168.1.1/resource", "192.168.1.1/resource"),
            ("http://example.com/res%24urce", "example.com/res$urce"),
            (
                "http://example.com/resource?foo=b%24r",
                "example.com/resource?foo=b$r",
            ),
            ("http://example.com/resource@300x", "example.com/resource@300x"),
            ("http://example.com:8080/resource", "example.com/resource"),
            ("http://user@example.com:8080/resource", "example.com/resource"),
            ("http://user:password@example.com:8080/resource", "example.com/resource"),
            # the two URI below are an illustration of a potential collision (two
            # differents URI leading to the same ZIM path)
            (
                (
                    "http://tmp.kiwix.org/ci/test-website/images/urlencoding1_ico%CC%82ne-"
                    "de%CC%81buter-Solidarite%CC%81-Nume%CC%81rique_1%40300x.png"
                ),
                (
                    "tmp.kiwix.org/ci/test-website/images/urlencoding1_icône-débuter-"
                    "Solidarité-Numérique_1@300x.png"
                ),
            ),
            (
                (
                    "https://tmp.kiwix.org/ci/test-website/images/urlencoding1_ico%CC%82ne-"
                    "de%CC%81buter-Solidarite%CC%81-Nume%CC%81rique_1@300x.png"
                ),
                (
                    "tmp.kiwix.org/ci/test-website/images/urlencoding1_icône-débuter-"
                    "Solidarité-Numérique_1@300x.png"
                ),
            ),
            # `.` and `..` dot-segments are escaped with a leading `_`, wherever
            # they appear (including a querystring folded into the path), since they
            # would otherwise be resolved away as RFC 3986 navigation instructions
            (
                "https://example.com/abc/de?f=12/../34",
                "example.com/abc/de?f=12/_../34",
            ),
            ("https://example.com/a/./b", "example.com/a/_./b"),
            ("https://example.com/a/..", "example.com/a/_.."),
            ("https://example.com/a/.", "example.com/a/_."),
            ("https://example.com/a/../../b", "example.com/a/_../_../b"),
            # look-alikes are not dot-segments and must be left untouched
            ("https://example.com/.foo", "example.com/.foo"),
            ("https://example.com/foo../bar", "example.com/foo../bar"),
            ("https://example.com/..foo/bar", "example.com/..foo/bar"),
            ("https://example.com/...", "example.com/..."),
            # a literal `_.`/`_..` segment is escaped the same way, with one more
            # leading `_`, so it never collides with the escaped form of an actual
            # dot-segment
            ("https://example.com/a/_./b", "example.com/a/__./b"),
            ("https://example.com/a/_../b", "example.com/a/__../b"),
            ("https://example.com/a/__./b", "example.com/a/___./b"),
            # an encoded `/` (%2F) in the path is kept encoded (and normalized to
            # uppercase) instead of being decoded to a literal `/`, so it stays
            # distinguishable from an actual path separator
            (
                "http://example.com/foo%2Fbar",
                "example.com/foo%2Fbar",
            ),
            (
                "http://example.com/foo%2fbar",
                "example.com/foo%2Fbar",
            ),
            (
                "http://example.com/foo/bar",
                "example.com/foo/bar",
            ),
            # other percent-encoded characters around an encoded `/`, including
            # multi-byte UTF-8 sequences, are still properly decoded
            (
                "http://example.com/r%C3%A9sum%C3%A9%2Fr%C3%A9sum%C3%A9",
                "example.com/résumé%2Frésumé",
            ),
        ],
    )
    def test_normalize(self, url: str, zim_path: str):
        assert (
            ArticleUrlRewriter.normalize(HttpUrl(url)).value
            == ZimPath(REPLAY_MARKER + zim_path).value
        )


class TestEscapeDotSegments:
    @pytest.mark.parametrize(
        "path,expected",
        [
            ("a/../b", "a/_../b"),
            ("a/./b", "a/_./b"),
            ("a/..", "a/_.."),
            ("a/.", "a/_."),
            ("a/../../b", "a/_../_../b"),
            (".", "_."),
            ("..", "_.."),
            ("", ""),
            ("a/.foo/b", "a/.foo/b"),
            ("a/foo../b", "a/foo../b"),
            ("a/..foo/b", "a/..foo/b"),
            ("a/.../b", "a/.../b"),
            # a literal `_.`/`_..` segment (i.e. already of the escaped form) is
            # escaped the same way, with one more leading `_`, forming a ladder that
            # never collides across levels
            ("a/_./b", "a/__./b"),
            ("a/_../b", "a/__../b"),
            ("a/__./b", "a/___./b"),
            ("a/__../b", "a/___../b"),
            ("_.", "__."),
            ("_..", "__.."),
            # three dots is not a dot-segment and is never escaped, so a literal
            # `_...` segment is never produced by this escaping and stays untouched
            ("a/_.../b", "a/_.../b"),
        ],
    )
    def test_escape_dot_segments(self, path: str, expected: str):
        assert ArticleUrlRewriter.escape_dot_segments(path) == expected


class TestUnescapeDotSegments:
    @pytest.mark.parametrize(
        "path,expected",
        [
            ("a/_../b", "a/../b"),
            ("a/_./b", "a/./b"),
            ("a/_..", "a/.."),
            ("a/_.", "a/."),
            ("a/_../_../b", "a/../../b"),
            ("_.", "."),
            ("_..", ".."),
            ("", ""),
            ("a/.foo/b", "a/.foo/b"),
            ("a/foo../b", "a/foo../b"),
            ("a/..foo/b", "a/..foo/b"),
            ("a/.../b", "a/.../b"),
            # the escaping ladder unwinds one level at a time
            ("a/__./b", "a/_./b"),
            ("a/__../b", "a/_../b"),
            ("a/___./b", "a/__./b"),
            ("a/___../b", "a/__../b"),
            ("__.", "_."),
            ("__..", "_.."),
            ("a/_.../b", "a/_.../b"),
        ],
    )
    def test_unescape_dot_segments(self, path: str, expected: str):
        assert ArticleUrlRewriter.unescape_dot_segments(path) == expected

    @pytest.mark.parametrize(
        "path",
        [
            "a/../b",
            "a/./b",
            "a/..",
            "a/.",
            ".",
            "..",
            "",
            "a/.foo/b",
            "a/foo../b",
            "a/..foo/b",
            "a/.../b",
            "a/_./b",
            "a/_../b",
            "a/__./b",
            "a/__../b",
        ],
    )
    def test_escape_unescape_dot_segments_roundtrip(self, path: str):
        assert (
            ArticleUrlRewriter.unescape_dot_segments(
                ArticleUrlRewriter.escape_dot_segments(path)
            )
            == path
        )


class TestDenormalize:
    @pytest.mark.parametrize(
        "url",
        [
            "https://example.com/",
            "https://example.com/resource",
            "https://example.com/resource/folder/sub.txt",
            "https://example.com/resource/folder/sub?foo=bar",
            "https://example.com/a/../b",
            "https://example.com/a/_./b",
            "https://example.com/foo%2Fbar",
            "https://example.com/r%C3%A9sum%C3%A9%2Fr%C3%A9sum%C3%A9",
            "https://example.com/?foo=ba+r",
            "https://xn--exmple-cva.com/resource",
        ],
    )
    def test_denormalize_roundtrip(self, url: str):
        # scheme is always normalized to https on the way back, and dropped port/
        # auth are never present in these cases, so a plain round-trip is expected
        assert (
            ArticleUrlRewriter.denormalize(
                ArticleUrlRewriter.normalize(HttpUrl(url))
            ).value
            == url
        )

    @pytest.mark.parametrize(
        "url,expected",
        [
            # scheme is always reconstructed as https, port is always dropped
            ("http://example.com:8080/resource", "https://example.com/resource"),
            # fuzzy-matched values can only be reconstructed to a plausible,
            # representative value, not byte-identical to the real original
            (
                "http://foobargooglevideo.com/videoplayback?id=1576&key=value",
                "https://googlevideo.com/videoplayback?id=1576",
            ),
            # a query value's original `+`/`%20` (both decode to space) can't be
            # told apart once normalized; `+` is always used when reconstructing
            (
                "https://example.com/foo?q=a+b%20c%2Bd",
                "https://example.com/foo?q=a+b+c%2Bd",
            ),
        ],
    )
    def test_denormalize_lossy(self, url: str, expected: str):
        assert (
            ArticleUrlRewriter.denormalize(
                ArticleUrlRewriter.normalize(HttpUrl(url))
            ).value
            == expected
        )

    def test_denormalize_requires_marker(self):
        with pytest.raises(ValueError, match="unmarked ZIM path"):
            ArticleUrlRewriter.denormalize(ZimPath("_zim_static/wombat.js"))


_empty_zimpath_set: set[ZimPath] = set()


class TestArticleUrlRewriter:
    @pytest.mark.parametrize(
        "original_content_url, expected_missing_zim_paths",
        [
            (
                "foo.html",
                _empty_zimpath_set,
            ),
            (
                "bar.html",
                {ZimPath(REPLAY_MARKER + "kiwix.org/a/article/bar.html")},
            ),
        ],
    )
    def test_missing_zim_paths(
        self,
        original_content_url: str,
        expected_missing_zim_paths: set[ZimPath],
    ):
        http_article_url = HttpUrl("https://kiwix.org/a/article/document.html")
        missing_zim_paths: set[ZimPath] = set()
        rewriter = ArticleUrlRewriter(
            article_url=http_article_url,
            existing_zim_paths={
                ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo.html")
            },
            missing_zim_paths=missing_zim_paths,
        )
        rewriter(original_content_url, base_href=None, rewrite_all_url=False)
        assert missing_zim_paths == expected_missing_zim_paths

    @pytest.mark.parametrize(
        "article_url, original_content_url, expected_rewrite_result, know_paths, "
        "rewrite_all_url",
        [
            (
                "https://kiwix.org/a/article/document.html",
                "foo.html",
                RewriteResult(
                    "https://kiwix.org/a/article/foo.html",
                    "foo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo.html"),
                ),
                ["kiwix.org/a/article/foo.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "foo.html#anchor1",
                RewriteResult(
                    "https://kiwix.org/a/article/foo.html#anchor1",
                    "foo.html#anchor1",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo.html"),
                ),
                ["kiwix.org/a/article/foo.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "foo.html?foo=bar",
                RewriteResult(
                    "https://kiwix.org/a/article/foo.html?foo=bar",
                    "foo.html%3Ffoo=bar",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo.html?foo=bar"),
                ),
                ["kiwix.org/a/article/foo.html?foo=bar"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "foo.html?foo=b%24ar",
                RewriteResult(
                    "https://kiwix.org/a/article/foo.html?foo=b%24ar",
                    "foo.html%3Ffoo=b%24ar",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo.html?foo=b$ar"),
                ),
                ["kiwix.org/a/article/foo.html?foo=b$ar"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "foo.html?foo=b%3Far",  # a query string with an encoded ? char in value
                RewriteResult(
                    "https://kiwix.org/a/article/foo.html?foo=b%3Far",
                    "foo.html%3Ffoo=b%3Far",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo.html?foo=b?ar"),
                ),
                ["kiwix.org/a/article/foo.html?foo=b?ar"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "foo%23bar.html",  # a path with an encoded # char
                RewriteResult(
                    "https://kiwix.org/a/article/foo%23bar.html",
                    "foo%23bar.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo#bar.html"),
                ),
                ["kiwix.org/a/article/foo#bar.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "foo%23bar.html#anchor1",  # encoded # char followed by a fragment
                RewriteResult(
                    "https://kiwix.org/a/article/foo%23bar.html#anchor1",
                    "foo%23bar.html#anchor1",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo#bar.html"),
                ),
                ["kiwix.org/a/article/foo#bar.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "foo.html?foo=b%23ar",  # a query string with an encoded # char
                RewriteResult(
                    "https://kiwix.org/a/article/foo.html?foo=b%23ar",
                    "foo.html%3Ffoo=b%23ar",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo.html?foo=b#ar"),
                ),
                ["kiwix.org/a/article/foo.html?foo=b#ar"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "fo%o.html",
                RewriteResult(
                    "https://kiwix.org/a/article/fo%o.html",
                    "fo%25o.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/fo%o.html"),
                ),
                ["kiwix.org/a/article/fo%o.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "foé.html",  # URL not matching RFC 3986 (found in invalid HTML doc)
                RewriteResult(
                    "https://kiwix.org/a/article/foé.html",
                    "fo%C3%A9.html",  # character is encoded so that URL match RFC 3986
                    ZimPath(
                        REPLAY_MARKER + "kiwix.org/a/article/foé.html"
                    ),  # but ZIM path is non-encoded
                ),
                ["kiwix.org/a/article/foé.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "./foo.html",
                RewriteResult(
                    "https://kiwix.org/a/article/foo.html",
                    "foo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo.html"),
                ),
                ["kiwix.org/a/article/foo.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "../foo.html",
                RewriteResult(
                    "https://kiwix.org/a/foo.html",
                    "https://kiwix.org/a/foo.html",  # Full URL since not in known URLs
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/foo.html"),
                ),
                ["kiwix.org/a/article/foo.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "../foo.html",
                RewriteResult(
                    "https://kiwix.org/a/foo.html",
                    "../foo.html",  # all URLs rewrite activated
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/foo.html"),
                ),
                ["kiwix.org/a/article/foo.html"],
                True,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "../foo.html",
                RewriteResult(
                    "https://kiwix.org/a/foo.html",
                    "../foo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/foo.html"),
                ),
                ["kiwix.org/a/foo.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "../bar/foo.html",
                RewriteResult(
                    "https://kiwix.org/a/bar/foo.html",
                    "https://kiwix.org/a/bar/foo.html",  # Full URL since not in known
                    # URLs
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/bar/foo.html"),
                ),
                ["kiwix.org/a/article/foo.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "../bar/foo.html",
                RewriteResult(
                    "https://kiwix.org/a/bar/foo.html",
                    "../bar/foo.html",  # all URLs rewrite activated
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/bar/foo.html"),
                ),
                ["kiwix.org/a/article/foo.html"],
                True,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "../bar/foo.html",
                RewriteResult(
                    "https://kiwix.org/a/bar/foo.html",
                    "../bar/foo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/bar/foo.html"),
                ),
                ["kiwix.org/a/bar/foo.html"],
                False,
            ),
            (  # we cannot go upper than host, so '../' in excess are removed
                "https://kiwix.org/a/article/document.html",
                "../../../../../foo.html",
                RewriteResult(
                    "https://kiwix.org/foo.html",
                    "../../foo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/foo.html"),
                ),
                ["kiwix.org/foo.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "foo?param=value",
                RewriteResult(
                    "https://kiwix.org/a/article/foo?param=value",
                    "foo%3Fparam=value",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo?param=value"),
                ),
                ["kiwix.org/a/article/foo?param=value"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "foo?param=value%2F",
                RewriteResult(
                    "https://kiwix.org/a/article/foo?param=value%2F",
                    "foo%3Fparam=value/",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo?param=value/"),
                ),
                ["kiwix.org/a/article/foo?param=value/"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "foo?param=value%2Fend",
                RewriteResult(
                    "https://kiwix.org/a/article/foo?param=value%2Fend",
                    "foo%3Fparam=value/end",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo?param=value/end"),
                ),
                ["kiwix.org/a/article/foo?param=value/end"],
                False,
            ),
            (
                # regression test for #316: '=' and ',' must not be encoded so that
                # e.g. the YouTube JS player can parse its own script URL properly,
                # while other reserved characters (e.g. '?') are still encoded
                "https://kiwix.org/a/article/document.html",
                "foo?k=ytembeds.base.en_US,foo.bar",
                RewriteResult(
                    "https://kiwix.org/a/article/foo?k=ytembeds.base.en_US,foo.bar",
                    "foo%3Fk=ytembeds.base.en_US,foo.bar",
                    ZimPath(
                        REPLAY_MARKER
                        + "kiwix.org/a/article/foo?k=ytembeds.base.en_US,foo.bar"
                    ),
                ),
                ["kiwix.org/a/article/foo?k=ytembeds.base.en_US,foo.bar"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "foo/",
                RewriteResult(
                    "https://kiwix.org/a/article/foo/",
                    "foo/",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo/"),
                ),
                ["kiwix.org/a/article/foo/"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "/fo o.html",
                RewriteResult(
                    "https://kiwix.org/fo o.html",
                    "../../fo%20o.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/fo o.html"),
                ),
                ["kiwix.org/fo o.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "/fo+o.html",
                RewriteResult(
                    "https://kiwix.org/fo+o.html",
                    "../../fo%2Bo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/fo+o.html"),
                ),
                ["kiwix.org/fo+o.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "/fo%2Bo.html",
                RewriteResult(
                    "https://kiwix.org/fo%2Bo.html",
                    "../../fo%2Bo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/fo+o.html"),
                ),
                ["kiwix.org/fo+o.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "/foo.html?param=val+ue",
                RewriteResult(
                    "https://kiwix.org/foo.html?param=val+ue",
                    "../../foo.html%3Fparam=val%20ue",
                    ZimPath(REPLAY_MARKER + "kiwix.org/foo.html?param=val ue"),
                ),
                ["kiwix.org/foo.html?param=val ue"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "/fo~o.html",
                RewriteResult(
                    "https://kiwix.org/fo~o.html",
                    "../../fo~o.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/fo~o.html"),
                ),
                ["kiwix.org/fo~o.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "/fo-o.html",
                RewriteResult(
                    "https://kiwix.org/fo-o.html",
                    "../../fo-o.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/fo-o.html"),
                ),
                ["kiwix.org/fo-o.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "/fo_o.html",
                RewriteResult(
                    "https://kiwix.org/fo_o.html",
                    "../../fo_o.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/fo_o.html"),
                ),
                ["kiwix.org/fo_o.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "/fo%7Eo.html",  # must not be encoded / must be decoded (RFC 3986 #2.3)
                RewriteResult(
                    "https://kiwix.org/fo%7Eo.html",
                    "../../fo~o.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/fo~o.html"),
                ),
                ["kiwix.org/fo~o.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "/fo%2Do.html",  # must not be encoded / must be decoded (RFC 3986 #2.3)
                RewriteResult(
                    "https://kiwix.org/fo%2Do.html",
                    "../../fo-o.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/fo-o.html"),
                ),
                ["kiwix.org/fo-o.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "/fo%5Fo.html",  # must not be encoded / must be decoded (RFC 3986 #2.3)
                RewriteResult(
                    "https://kiwix.org/fo%5Fo.html",
                    "../../fo_o.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/fo_o.html"),
                ),
                ["kiwix.org/fo_o.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "/foo%2Ehtml",  # must not be encoded / must be decoded (RFC 3986 #2.3)
                RewriteResult(
                    "https://kiwix.org/foo%2Ehtml",
                    "../../foo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/foo.html"),
                ),
                ["kiwix.org/foo.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "#anchor1",
                RewriteResult(
                    "https://kiwix.org/a/article/document.html#anchor1",
                    "#anchor1",
                    None,
                ),
                ["kiwix.org/a/article/document.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/",
                "#anchor1",
                RewriteResult(
                    "https://kiwix.org/a/article/#anchor1",
                    "#anchor1",
                    None,
                ),
                ["kiwix.org/a/article/"],
                False,
            ),
            (
                "https://kiwix.org/a/article/",
                "../article/",
                RewriteResult(
                    "https://kiwix.org/a/article/",
                    "./",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/"),
                ),
                ["kiwix.org/a/article/"],
                False,
            ),
        ],
    )
    def test_relative_url(
        self,
        article_url: str,
        know_paths: list[str],
        original_content_url: str,
        expected_rewrite_result: RewriteResult,
        *,
        rewrite_all_url: bool,
    ):
        http_article_url = HttpUrl(article_url)
        rewriter = ArticleUrlRewriter(
            article_url=http_article_url,
            existing_zim_paths={ZimPath(REPLAY_MARKER + path) for path in know_paths},
        )
        assert (
            rewriter(
                original_content_url, base_href=None, rewrite_all_url=rewrite_all_url
            )
            == expected_rewrite_result
        )

    @pytest.mark.parametrize(
        "article_url, original_content_url, expected_rewrite_result",
        [
            (
                "https://example.com/index.html",
                "https://example.com/a///b",
                RewriteResult(
                    "https://example.com/a///b",
                    "a///b",
                    ZimPath(REPLAY_MARKER + "example.com/a///b"),
                ),
            ),
            (
                "https://example.com/index.html",
                "https://example.com/p?q=x//y",
                RewriteResult(
                    "https://example.com/p?q=x//y",
                    "p%3Fq=x//y",
                    ZimPath(REPLAY_MARKER + "example.com/p?q=x//y"),
                ),
            ),
            (
                "https://example.com/index.html",
                "https://example.com/a//b/",
                RewriteResult(
                    "https://example.com/a//b/",
                    "a//b/",
                    ZimPath(REPLAY_MARKER + "example.com/a//b/"),
                ),
            ),
            (
                "https://example.com/x//y/page.html",
                "https://example.com/x//y/other.html",
                RewriteResult(
                    "https://example.com/x//y/other.html",
                    "other.html",
                    ZimPath(REPLAY_MARKER + "example.com/x//y/other.html"),
                ),
            ),
            (
                "https://example.com/x//y/page.html",
                "https://example.com/x//z.html",
                RewriteResult(
                    "https://example.com/x//z.html",
                    "../z.html",
                    ZimPath(REPLAY_MARKER + "example.com/x//z.html"),
                ),
            ),
            (
                "https://example.com/x//y/page.html",
                "/a.html",
                RewriteResult(
                    "https://example.com/a.html",
                    "../../../a.html",
                    ZimPath(REPLAY_MARKER + "example.com/a.html"),
                ),
            ),
            (
                "https://example.com/x//y/page.html",
                "other.html",
                RewriteResult(
                    "https://example.com/x//y/other.html",
                    "other.html",
                    ZimPath(REPLAY_MARKER + "example.com/x//y/other.html"),
                ),
            ),
            (
                "https://example.com/x//y/page.html",
                "../z.html",
                RewriteResult(
                    "https://example.com/x//z.html",
                    "../z.html",
                    ZimPath(REPLAY_MARKER + "example.com/x//z.html"),
                ),
            ),
        ],
    )
    def test_relative_url_keeps_consecutive_slashes(
        self,
        article_url: str,
        original_content_url: str,
        expected_rewrite_result: RewriteResult,
    ):
        """The link must point to the ZIM path, consecutive slashes included"""
        rewriter = ArticleUrlRewriter(article_url=HttpUrl(article_url))
        assert (
            rewriter(original_content_url, base_href=None, rewrite_all_url=True)
            == expected_rewrite_result
        )

    def test_relative_url_query_only_reference(self):
        """A query-only reference keeps the article's path but its own query"""
        rewriter = ArticleUrlRewriter(
            article_url=HttpUrl("https://example.com/index.html?old=1")
        )
        assert rewriter(
            "?page=2", base_href=None, rewrite_all_url=True
        ) == RewriteResult(
            "https://example.com/index.html?page=2",
            "index.html%3Fpage=2",
            ZimPath(REPLAY_MARKER + "example.com/index.html?page=2"),
        )

    @pytest.mark.parametrize(
        "article_url, original_content_url, expected_rewritten_url",
        [
            # leading empty segments must not make the link absolute (`/b`) or
            # scheme-relative (`//b`)
            ("https://example.com/index.html", "https://example.com//b", ".//b"),
            ("https://example.com/index.html", "https://example.com///b", ".///b"),
            # empty segment right after the shared directory
            ("https://example.com/a/index.html", "https://example.com/a//b", ".//b"),
            (
                "https://example.com/a/b/index.html",
                "https://example.com//c",
                "../..//c",
            ),
            ("https://example.com/index.html", "https://example.com/a///b", "a///b"),
            ("https://example.com/index.html", "https://example.com/p?q=x//y", None),
            ("https://example.com/index.html", "https://example.com/a//b/", "a//b/"),
            (
                "https://example.com/x//y/page.html",
                "https://example.com/x//z.html",
                None,
            ),
            ("https://example.com/x//y/page.html", "https://example.com/a.html", None),
            # a `..` dot-segment folded into the path (e.g. from a querystring) must
            # not be resolved as navigation when the link is followed back
            (
                "https://kiwix.org/common/sub/page.html",
                "https://kiwix.org/common/sub/xtree.html?css=../../prg",
                "xtree.html%3Fcss=../_../prg",
            ),
            (
                "https://example.com/index.html",
                "https://example.com/a/../b",
                "a/_../b",
            ),
        ],
    )
    def test_relative_url_round_trip(
        self,
        article_url: str,
        original_content_url: str,
        expected_rewritten_url: str | None,
    ):
        """Resolving the rewritten link from the article gives back its ZIM path"""
        rewriter = ArticleUrlRewriter(article_url=HttpUrl(article_url))
        result = rewriter(original_content_url, base_href=None, rewrite_all_url=True)
        if expected_rewritten_url is not None:
            assert result.rewriten_url == expected_rewritten_url
        assert result.zim_path is not None
        assert not result.rewriten_url.startswith("/")
        assert (
            unquote(_resolve_relative_reference(article_url, result.rewriten_url))
            == result.zim_path.value
        )

    @pytest.mark.parametrize(
        "article_url, original_content_url, expected_rewrite_result, know_paths, "
        "rewrite_all_url",
        [
            (
                "https://kiwix.org/a/article/document.html",
                "/foo.html",
                RewriteResult(
                    "https://kiwix.org/foo.html",
                    "../../foo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/foo.html"),
                ),
                ["kiwix.org/foo.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "/bar.html",
                RewriteResult(
                    "https://kiwix.org/bar.html",
                    "https://kiwix.org/bar.html",  # Full URL since not in known URLs
                    ZimPath(REPLAY_MARKER + "kiwix.org/bar.html"),
                ),
                ["kiwix.org/foo.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "/bar.html",
                RewriteResult(
                    "https://kiwix.org/bar.html",
                    "../../bar.html",  # all URLs rewrite activated
                    ZimPath(REPLAY_MARKER + "kiwix.org/bar.html"),
                ),
                ["kiwix.org/foo.html"],
                True,
            ),
        ],
    )
    def test_absolute_path_url(
        self,
        article_url: str,
        know_paths: list[str],
        original_content_url: str,
        expected_rewrite_result: RewriteResult,
        *,
        rewrite_all_url: bool,
    ):
        http_article_url = HttpUrl(article_url)
        rewriter = ArticleUrlRewriter(
            article_url=http_article_url,
            existing_zim_paths={ZimPath(REPLAY_MARKER + path) for path in know_paths},
        )
        assert (
            rewriter(
                original_content_url, base_href=None, rewrite_all_url=rewrite_all_url
            )
            == expected_rewrite_result
        )

    @pytest.mark.parametrize(
        "article_url, original_content_url, expected_rewrite_result, know_paths, "
        "rewrite_all_url",
        [
            (
                "https://kiwix.org/a/article/document.html",
                "//kiwix.org/foo.html",
                RewriteResult(
                    "https://kiwix.org/foo.html",
                    "../../foo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/foo.html"),
                ),
                ["kiwix.org/foo.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "//kiwix.org/bar.html",
                RewriteResult(
                    "https://kiwix.org/bar.html",
                    "https://kiwix.org/bar.html",  # Full URL since not in known URLs
                    ZimPath(REPLAY_MARKER + "kiwix.org/bar.html"),
                ),
                ["kiwix.org/foo.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "//kiwix.org/bar.html",
                RewriteResult(
                    "https://kiwix.org/bar.html",
                    "../../bar.html",  # all URLs rewrite activated
                    ZimPath(REPLAY_MARKER + "kiwix.org/bar.html"),
                ),
                ["kiwix.org/foo.html"],
                True,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "//acme.com/foo.html",
                RewriteResult(
                    "https://acme.com/foo.html",
                    "../../../acme.com/foo.html",
                    ZimPath(REPLAY_MARKER + "acme.com/foo.html"),
                ),
                ["acme.com/foo.html"],
                False,
            ),
            (
                "http://kiwix.org/a/article/document.html",
                "//acme.com/bar.html",
                RewriteResult(
                    "http://acme.com/bar.html",
                    "http://acme.com/bar.html",  # Full URL since not in known URLs
                    ZimPath(REPLAY_MARKER + "acme.com/bar.html"),
                ),
                ["kiwix.org/foo.html"],
                False,
            ),
            (
                "https://kiwix.org/a/article/document.html",
                "//acme.com/bar.html",
                RewriteResult(
                    "https://acme.com/bar.html",
                    "../../../acme.com/bar.html",  # all URLs rewrite activated
                    ZimPath(REPLAY_MARKER + "acme.com/bar.html"),
                ),
                ["kiwix.org/foo.html"],
                True,
            ),
            (  # puny-encoded host is transformed into url-encoded value
                "https://kiwix.org/a/article/document.html",
                "//xn--exmple-cva.com/a/article/document.html",
                RewriteResult(
                    "https://xn--exmple-cva.com/a/article/document.html",
                    "../../../ex%C3%A9mple.com/a/article/document.html",
                    ZimPath(REPLAY_MARKER + "exémple.com/a/article/document.html"),
                ),
                ["exémple.com/a/article/document.html"],
                False,
            ),
            (  # host who should be puny-encoded ir transformed into url-encoded value
                "https://kiwix.org/a/article/document.html",
                "//exémple.com/a/article/document.html",
                RewriteResult(
                    "https://exémple.com/a/article/document.html",
                    "../../../ex%C3%A9mple.com/a/article/document.html",
                    ZimPath(REPLAY_MARKER + "exémple.com/a/article/document.html"),
                ),
                ["exémple.com/a/article/document.html"],
                False,
            ),
        ],
    )
    def test_absolute_scheme_url(
        self,
        article_url: str,
        know_paths: list[str],
        original_content_url: str,
        expected_rewrite_result: RewriteResult,
        *,
        rewrite_all_url: bool,
    ):
        http_article_url = HttpUrl(article_url)
        rewriter = ArticleUrlRewriter(
            article_url=http_article_url,
            existing_zim_paths={ZimPath(REPLAY_MARKER + path) for path in know_paths},
        )
        assert (
            rewriter(
                original_content_url, base_href=None, rewrite_all_url=rewrite_all_url
            )
            == expected_rewrite_result
        )

    @pytest.mark.parametrize(
        "article_url, original_content_url, expected_rewriten_result, know_paths, "
        "rewrite_all_url",
        [
            pytest.param(
                "https://kiwix.org/a/article/document.html",
                "https://foo.org/a/article/document.html",
                RewriteResult(
                    "https://foo.org/a/article/document.html",
                    "../../../foo.org/a/article/document.html",
                    ZimPath(REPLAY_MARKER + "foo.org/a/article/document.html"),
                ),
                ["foo.org/a/article/document.html"],
                False,
                id="simple",
            ),
            pytest.param(
                "https://kiwix.org/a/article/document.html",
                "http://foo.org/a/article/document.html",
                RewriteResult(
                    "http://foo.org/a/article/document.html",
                    "../../../foo.org/a/article/document.html",
                    ZimPath(REPLAY_MARKER + "foo.org/a/article/document.html"),
                ),
                ["foo.org/a/article/document.html"],
                False,
                id="http_https",
            ),
            pytest.param(
                "http://kiwix.org/a/article/document.html",
                "https://foo.org/a/article/document.html",
                RewriteResult(
                    "https://foo.org/a/article/document.html",
                    "../../../foo.org/a/article/document.html",
                    ZimPath(REPLAY_MARKER + "foo.org/a/article/document.html"),
                ),
                ["foo.org/a/article/document.html"],
                False,
                id="https_http",
            ),
            pytest.param(
                "http://kiwix.org/a/article/document.html",
                "https://user:password@foo.org:8080/a/article/document.html",
                RewriteResult(
                    "https://user:password@foo.org:8080/a/article/document.html",
                    "../../../foo.org/a/article/document.html",
                    ZimPath(REPLAY_MARKER + "foo.org/a/article/document.html"),
                ),
                ["foo.org/a/article/document.html"],
                False,
                id="user_pass",
            ),
            pytest.param(  # Full URL since not in known URLs
                "https://kiwix.org/a/article/document.html",
                "https://foo.org/a/article/document.html",
                RewriteResult(
                    "https://foo.org/a/article/document.html",
                    "https://foo.org/a/article/document.html",
                    ZimPath(REPLAY_MARKER + "foo.org/a/article/document.html"),
                ),
                ["kiwix.org/a/article/foo/"],
                False,
                id="not_known",
            ),
            pytest.param(  # all URLs rewrite activated
                "https://kiwix.org/a/article/document.html",
                "https://foo.org/a/article/document.html",
                RewriteResult(
                    "https://foo.org/a/article/document.html",
                    "../../../foo.org/a/article/document.html",
                    ZimPath(REPLAY_MARKER + "foo.org/a/article/document.html"),
                ),
                ["kiwix.org/a/article/foo/"],
                True,
                id="not_known_rewrite_all",
            ),
            pytest.param(  # puny-encoded host is transformed into url-encoded value
                "https://kiwix.org/a/article/document.html",
                "https://xn--exmple-cva.com/a/article/document.html",
                RewriteResult(
                    "https://xn--exmple-cva.com/a/article/document.html",
                    "../../../ex%C3%A9mple.com/a/article/document.html",
                    ZimPath(REPLAY_MARKER + "exémple.com/a/article/document.html"),
                ),
                ["exémple.com/a/article/document.html"],
                False,
                id="punny_encoded",
            ),
            pytest.param(  # host who should be puny-encoded is transformed into
                # url-encoded value
                "https://kiwix.org/a/article/document.html",
                "https://exémple.com/a/article/document.html",
                RewriteResult(
                    "https://exémple.com/a/article/document.html",
                    "../../../ex%C3%A9mple.com/a/article/document.html",
                    ZimPath(REPLAY_MARKER + "exémple.com/a/article/document.html"),
                ),
                ["exémple.com/a/article/document.html"],
                False,
                id="should_be_punny_encoded",
            ),
        ],
    )
    def test_absolute_url(
        self,
        article_url: str,
        know_paths: list[str],
        original_content_url: str,
        expected_rewriten_result: RewriteResult,
        *,
        rewrite_all_url: bool,
    ):
        http_article_url = HttpUrl(article_url)
        rewriter = ArticleUrlRewriter(
            article_url=http_article_url,
            existing_zim_paths={ZimPath(REPLAY_MARKER + path) for path in know_paths},
        )
        assert (
            rewriter(
                original_content_url, base_href=None, rewrite_all_url=rewrite_all_url
            )
            == expected_rewriten_result
        )

    @pytest.mark.parametrize(
        "original_content_url, rewrite_all_url",
        [
            ("data:0548datacontent", False),
            ("blob:exemple.com/url", False),
            ("mailto:bob@acme.com", False),
            ("tel:+33.1.12.12.23", False),
            ("data:0548datacontent", True),
            ("blob:exemple.com/url", True),
            ("mailto:bob@acme.com", True),
            ("tel:+33.1.12.12.23", True),
        ],
    )
    # other schemes are never rewritten, even when rewrite_all_url is true
    def test_no_rewrite_other_schemes(
        self, original_content_url: str, *, rewrite_all_url: bool
    ):
        article_url = HttpUrl("https://kiwix.org/a/article/document.html")
        rewriter = ArticleUrlRewriter(article_url=article_url)
        assert rewriter(
            original_content_url, base_href=None, rewrite_all_url=rewrite_all_url
        ) == RewriteResult(original_content_url, original_content_url, None)

    @pytest.mark.parametrize(
        "original_content_url, know_path, base_href, expected_rewriten_result",
        [
            pytest.param(
                "foo.html",
                "kiwix.org/a/article/foo.html",
                None,
                RewriteResult(
                    "https://kiwix.org/a/article/foo.html",
                    "foo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo.html"),
                ),
                id="no_base",
            ),
            pytest.param(
                "foo.html",
                "kiwix.org/a/foo.html",
                "../",
                RewriteResult(
                    "https://kiwix.org/a/foo.html",
                    "../foo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/foo.html"),
                ),
                id="parent_base",
            ),
            pytest.param(
                "foo.html",
                "kiwix.org/a/bar/foo.html",
                "../bar/",
                RewriteResult(
                    "https://kiwix.org/a/bar/foo.html",
                    "../bar/foo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/bar/foo.html"),
                ),
                id="base_in_another_folder",
            ),
            pytest.param(
                "foo.html",
                "www.example.com/foo.html",
                "https://www.example.com/",
                RewriteResult(
                    "https://www.example.com/foo.html",
                    "../../../www.example.com/foo.html",
                    ZimPath(REPLAY_MARKER + "www.example.com/foo.html"),
                ),
                id="base_on_absolute_url",
            ),
            pytest.param(
                "foo.html",
                "kiwix.org/a/a//bar/foo.html",
                "../a//bar/",
                RewriteResult(
                    "https://kiwix.org/a/a//bar/foo.html",
                    "../a//bar/foo.html",
                    ZimPath(REPLAY_MARKER + "kiwix.org/a/a//bar/foo.html"),
                ),
                id="base_with_consecutive_slashes",
            ),
        ],
    )
    def test_base_href(
        self,
        original_content_url: str,
        know_path: str,
        base_href: str,
        expected_rewriten_result: str,
    ):
        rewriter = ArticleUrlRewriter(
            article_url=HttpUrl("https://kiwix.org/a/article/document.html"),
            existing_zim_paths={ZimPath(REPLAY_MARKER + know_path)},
        )
        assert (
            rewriter(original_content_url, base_href=base_href, rewrite_all_url=False)
            == expected_rewriten_result
        )

    @pytest.mark.parametrize(
        "article_path, item_path, expected_uri",
        [
            # both marked (the normal case, as produced by normalize()): the marker
            # is a shared leading segment between the two paths, canceling out on
            # its own in the relative-path computation and never appearing in the
            # computed href, the same way e.g. a shared hostname segment would
            (
                ZimPath(REPLAY_MARKER + "kiwix.org/a/article/document.html"),
                ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo.html"),
                "foo.html",
            ),
            # article_path unmarked (e.g. a static asset path built directly, like
            # `_zim_static/__wb_module_decl.js`), item_path marked: there is no
            # shared prefix to cancel out against the (always unmarked)
            # `_zim_static/` article_path, so the marker shows up in the computed
            # href, same as any other non-shared leading segment would
            (
                ZimPath("_zim_static/"),
                ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo.html"),
                "../" + REPLAY_MARKER + "kiwix.org/a/article/foo.html",
            ),
            # the reverse: article_path marked, item_path unmarked; one more level
            # than if article_path were unmarked too, since the marker segment
            # itself must now be walked up through as well
            (
                ZimPath(REPLAY_MARKER + "kiwix.org/a/article/document.html"),
                ZimPath("_zim_static/wombat.js"),
                "../../../../_zim_static/wombat.js",
            ),
        ],
    )
    def test_get_document_uri_marker_mismatch(
        self, article_path: ZimPath, item_path: ZimPath, expected_uri: str
    ):
        rewriter = ArticleUrlRewriter(
            article_url=HttpUrl("https://kiwix.org/a/article/document.html"),
            article_path=article_path,
        )
        assert rewriter.get_document_uri(item_path, "") == expected_uri


class CustomRewriter(ArticleUrlRewriter):
    """Sample class using the rewriting result to process items to download

    This mimic this typical usage by mindtouch scraper so that we check this is still
    working as expected since it is the only usage so far of this information
    """

    def __init__(
        self,
        *,
        article_url: HttpUrl,
        article_path: ZimPath | None = None,
        existing_zim_paths: set[ZimPath] | None = None,
        missing_zim_paths: set[ZimPath] | None = None,
    ):
        super().__init__(
            article_url=article_url,
            article_path=article_path,
            existing_zim_paths=existing_zim_paths,
            missing_zim_paths=missing_zim_paths,
        )
        self.items_to_download: dict[ZimPath, set[HttpUrl]] = {}

    def __call__(
        self, item_url: str, base_href: str | None, *, rewrite_all_url: bool = True
    ) -> RewriteResult:
        result = super().__call__(item_url, base_href, rewrite_all_url=rewrite_all_url)
        if result.zim_path is None:
            return result
        if self.existing_zim_paths and result.zim_path not in self.existing_zim_paths:
            return result
        if result.zim_path in self.items_to_download:
            self.items_to_download[result.zim_path].add(HttpUrl(result.absolute_url))
        else:
            self.items_to_download[result.zim_path] = {HttpUrl(result.absolute_url)}
        return result


class TestCustomRewriter:
    def test_items_to_download(self):
        rewriter = CustomRewriter(
            article_url=HttpUrl("https://kiwix.org/a/article/document.html"),
            existing_zim_paths={
                ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo.html"),
                ZimPath(REPLAY_MARKER + "kiwix.org/a/article/bar.html"),
            },
        )
        rewriter("foo.html#anchor1", base_href=None, rewrite_all_url=False)
        rewriter("foo.html#anchor2", base_href=None, rewrite_all_url=False)
        rewriter("bar.html", base_href=None, rewrite_all_url=False)
        rewriter("missing.html", base_href=None, rewrite_all_url=False)
        assert rewriter.items_to_download == {
            ZimPath(REPLAY_MARKER + "kiwix.org/a/article/foo.html"): {
                HttpUrl("https://kiwix.org/a/article/foo.html#anchor1"),
                HttpUrl("https://kiwix.org/a/article/foo.html#anchor2"),
            },
            ZimPath(REPLAY_MARKER + "kiwix.org/a/article/bar.html"): {
                HttpUrl("https://kiwix.org/a/article/bar.html")
            },
        }


class TestHttpUrl:
    @pytest.mark.parametrize(
        "http_url",
        [("https://bob@acme.com"), ("http://bob@acme.com"), ("hTtPs://bob@acme.com")],
    )
    def test_good_http_urls(self, http_url: str):
        HttpUrl(http_url)

    @pytest.mark.parametrize(
        "http_url",
        [("mailto:bob@acme.com"), ("tel:+41.34.34"), ("mailto:https://bob@acme.com")],
    )
    def test_bad_http_urls_scheme(self, http_url: str):
        with pytest.raises(ValueError, match="Incorrect HttpUrl scheme in value"):
            HttpUrl(http_url)

    def test_http_urls_eq(self):
        assert HttpUrl("http://bob@acme.com") == HttpUrl("http://bob@acme.com")

    def test_http_urls_hash(self):
        assert (
            HttpUrl("http://bob@acme.com").__hash__()
            == HttpUrl("http://bob@acme.com").__hash__()
        )

    def test_http_urls_str(self):
        assert str(HttpUrl("http://bob@acme.com")) == "HttpUrl(http://bob@acme.com)"
        assert f"{HttpUrl('http://bob@acme.com')}" == "HttpUrl(http://bob@acme.com)"

    def test_bad_http_urls_no_host(self):
        with pytest.raises(ValueError, match="Unsupported empty hostname in value"):
            HttpUrl("https:///bob/index.html")

    def test_bad_http_urls_no_upper(self):
        with pytest.raises(
            ValueError, match="Unsupported upper-case chars in hostname"
        ):
            HttpUrl("https://aCmE.COM/index.html")


class TestZimPath:
    @pytest.mark.parametrize(
        "path",
        [
            ("content/index.html"),
            ("index.html"),
            # a value prefixed with REPLAY_MARKER (as produced by `normalize`) is
            # just as valid as an unmarked one
            (REPLAY_MARKER + "content/index.html"),
            (REPLAY_MARKER + "index.html"),
            # REPLAY_MARKER's `-` (not a valid scheme's first character) followed
            # immediately by `/` makes it structurally impossible for urlsplit to
            # detect a scheme or netloc in anything that follows the marker, so
            # even a value that would otherwise be rejected is accepted once marked
            (REPLAY_MARKER + "https://bob@acme.com"),
        ],
    )
    def test_good_zim_path(self, path: str):
        ZimPath(path)

    @pytest.mark.parametrize(
        "path",
        [
            ("https://bob@acme.com"),
            ("http://bob@acme.com"),
            ("mailto:bob@acme.com"),
            ("tel:+41.34.34"),
            ("mailto:https://bob@acme.com"),
        ],
    )
    def test_bad_zim_path_scheme(self, path: str):
        with pytest.raises(ValueError, match="Unexpected scheme in value"):
            ZimPath(path)

    @pytest.mark.parametrize(
        "path",
        [
            ("//acme.com/content/index.html"),
        ],
    )
    def test_bad_zim_path_hostname(self, path: str):
        with pytest.raises(ValueError, match="Unexpected hostname in value"):
            ZimPath(path)

    @pytest.mark.parametrize(
        "path",
        [
            ("//bob@/content/index.html"),
        ],
    )
    def test_bad_zim_path_user(self, path: str):
        with pytest.raises(ValueError, match="Unexpected username in value"):
            ZimPath(path)

    @pytest.mark.parametrize(
        "path",
        [
            ("//:pass@/content/index.html"),
        ],
    )
    def test_bad_zim_path_pass(self, path: str):
        with pytest.raises(ValueError, match="Unexpected password in value"):
            ZimPath(path)

    def test_zim_path_eq(self):
        assert ZimPath("content/index.html") == ZimPath("content/index.html")

    def test_zim_path_hash(self):
        assert (
            ZimPath("content/index.html").__hash__()
            == ZimPath("content/index.html").__hash__()
        )

    def test_zim_path_str(self):
        assert str(ZimPath("content/index.html")) == "ZimPath(content/index.html)"
        assert f"{ZimPath('content/index.html')}" == "ZimPath(content/index.html)"


def test_urljoin_rejects_empty_base():
    with pytest.raises(AssertionError, match="base must be a non-empty absolute URL"):
        _urljoin("", "foo.html")


def test_remove_dot_segments_rejects_path_without_leading_slash():
    with pytest.raises(AssertionError, match="path must start with '/'"):
        _remove_dot_segments("foo/bar")


@pytest.mark.parametrize(
    "path,expected",
    [
        ("/foo/bar", "/foo/bar"),
        ("/foo%2Fbar", "/foo%2Fbar"),
        ("/foo%2fbar", "/foo%2Fbar"),  # normalized to uppercase
        ("/foo%2F%2Fbar", "/foo%2F%2Fbar"),
        ("/r%C3%A9sum%C3%A9%2Fr%C3%A9sum%C3%A9", "/résumé%2Frésumé"),
        ("/%24%2F%24", "/$%2F$"),
        ("", ""),
    ],
)
def test_unquote_path(path: str, expected: str):
    assert _unquote_path(path) == expected


def _resolve_relative_reference(base_url: str, reference: str) -> str:
    """Resolve a relative-path reference as browsers do (RFC 3986 section 5.2)

    Unlike `urllib.parse.urljoin`, empty path segments are kept. Returns the host
    and path of the resolved URL, i.e. the form of a ZIM path (including its
    `REPLAY_MARKER` prefix).
    """
    base = urlsplit(base_url)
    merged_path = base.path.rpartition("/")[0] + "/" + reference.partition("#")[0]
    return f"{REPLAY_MARKER}{base.netloc}{_remove_dot_segments(merged_path)}"


class TestMissingDataPrefixRecovery:
    @pytest.mark.parametrize(
        "item_url, expected_data_url",
        [
            pytest.param(
                "image/jpeg;base64,/9j/4AAQSkZJRg==",
                "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
                id="relative_image_jpeg",
            ),
            pytest.param(
                "/image/png;base64,iVBORw0KGgo=",
                "data:image/png;base64,iVBORw0KGgo=",
                id="root_relative_image_png",
            ),
            pytest.param(
                "./image/png;base64,iVBORw0KGgo=",
                "data:image/png;base64,iVBORw0KGgo=",
                id="dot_relative_image_png",
            ),
            pytest.param(
                "../image/png;base64,iVBORw0KGgo=",
                "data:image/png;base64,iVBORw0KGgo=",
                id="parent_relative_image_png",
            ),
            pytest.param(
                "https://istmat.org/node/image/jpeg;base64,/9j/4AAQSkZJRg==",
                "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
                id="http_resolved_https",
            ),
            pytest.param(
                "http://istmat.org/image/png;base64,iVBORw0KGgo=",
                "data:image/png;base64,iVBORw0KGgo=",
                id="http_resolved_http",
            ),
            pytest.param(
                "//istmat.org/node/image/jpeg;base64,/9j/4AAQSkZJRg==",
                "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
                id="protocol_relative_resolved",
            ),
            pytest.param(
                "//image/jpeg;base64,/9j/4AAQSkZJRg==",
                "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
                id="protocol_relative_media_type",
            ),
            pytest.param(
                "data://image/jpeg;base64,/9j/4AAQSkZJRg==",
                "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
                id="malformed_data_double_slash",
            ),
            pytest.param(
                "data:///image/png;base64,iVBORw0KGgo=",
                "data:image/png;base64,iVBORw0KGgo=",
                id="malformed_data_triple_slash",
            ),
            pytest.param(
                "DATA://image/jpeg;base64,/9j/4AAQSkZJRg==",
                "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
                id="malformed_data_uppercase_scheme",
            ),
            pytest.param(
                "image/svg+xml;base64,PHN2Zy8+",
                "data:image/svg+xml;base64,PHN2Zy8+",
                id="svg_plus_xml_mediatype",
            ),
            pytest.param(
                "text/plain;charset=utf-8;base64,SGVsbG8=",
                "data:text/plain;charset=utf-8;base64,SGVsbG8=",
                id="mediatype_with_charset_param",
            ),
            pytest.param(
                "application/vnd.ms-fontobject;base64,AAAA",
                "data:application/vnd.ms-fontobject;base64,AAAA",
                id="vendor_mediatype",
            ),
            pytest.param(
                "  image/jpeg;base64,/9j/4AAQ\n SkZJ\r\n\tRg==  ",
                "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
                id="whitespace_in_base64_payload",
            ),
            pytest.param(
                "image/png;BASE64,iVBORw0KGgo=",
                "data:image/png;base64,iVBORw0KGgo=",
                id="uppercase_base64_marker",
            ),
            pytest.param(
                "https://istmat.org/node/image/jpeg;base64," + "A" * 200_000 + "==",
                "data:image/jpeg;base64," + "A" * 200_000 + "==",
                id="large_200kb_payload",
            ),
        ],
    )
    @pytest.mark.parametrize("rewrite_all_url", [True, False])
    def test_recover_missing_data_prefix(
        self,
        item_url: str,
        expected_data_url: str,
        *,
        rewrite_all_url: bool,
    ):
        rewriter = ArticleUrlRewriter(
            article_url=HttpUrl("https://istmat.org/node/42"),
        )
        assert rewriter(
            item_url, base_href=None, rewrite_all_url=rewrite_all_url
        ) == RewriteResult(
            absolute_url=expected_data_url,
            rewriten_url=expected_data_url,
            zim_path=None,
        )

    @pytest.mark.parametrize(
        "item_url, expected_absolute_url, expected_rewriten_url, expected_zim_path",
        [
            pytest.param(
                "https://example.com/foo/bar;base64,SGVsbG8=",
                "https://example.com/foo/bar;base64,SGVsbG8=",
                "../../example.com/foo/bar%3Bbase64,SGVsbG8=",
                "example.com/foo/bar;base64,SGVsbG8=",
                id="invalid_media_type",
            ),
            pytest.param(
                "https://example.com/image/jpeg;base64,",
                "https://example.com/image/jpeg;base64,",
                "../../example.com/image/jpeg%3Bbase64,",
                "example.com/image/jpeg;base64,",
                id="empty_payload",
            ),
            pytest.param(
                "https://example.com/image/jpeg;base64,   ",
                "https://example.com/image/jpeg;base64,",
                "../../example.com/image/jpeg%3Bbase64,",
                "example.com/image/jpeg;base64,",
                id="whitespace_only_payload",
            ),
            pytest.param(
                "https://example.com/image/jpeg;base64,index.html",
                "https://example.com/image/jpeg;base64,index.html",
                "../../example.com/image/jpeg%3Bbase64,index.html",
                "example.com/image/jpeg;base64,index.html",
                id="invalid_base64_dot",
            ),
            pytest.param(
                "https://example.com/image/jpeg;base64,abc===",
                "https://example.com/image/jpeg;base64,abc===",
                "../../example.com/image/jpeg%3Bbase64,abc===",
                "example.com/image/jpeg;base64,abc===",
                id="too_many_padding_equals",
            ),
            pytest.param(
                "https://example.com/image/jpeg;base64,==",
                "https://example.com/image/jpeg;base64,==",
                "../../example.com/image/jpeg%3Bbase64,==",
                "example.com/image/jpeg;base64,==",
                id="only_padding_equals",
            ),
            pytest.param(
                "https://example.com/image/jpeg;base64,SGVsbG8=?w=100",
                "https://example.com/image/jpeg;base64,SGVsbG8=?w=100",
                "../../example.com/image/jpeg%3Bbase64,SGVsbG8=%3Fw=100",
                "example.com/image/jpeg;base64,SGVsbG8=?w=100",
                id="query_after_payload",
            ),
            pytest.param(
                "https://example.com/search?q=image/jpeg;base64,SGVsbG8=",
                "https://example.com/search?q=image/jpeg;base64,SGVsbG8=",
                "../../example.com/search%3Fq=image/jpeg%3Bbase64,SGVsbG8=",
                "example.com/search?q=image/jpeg;base64,SGVsbG8=",
                id="marker_inside_query",
            ),
            pytest.param(
                "https://example.com/page#image/jpeg;base64,SGVsbG8=",
                "https://example.com/page#image/jpeg;base64,SGVsbG8=",
                "../../example.com/page#image/jpeg;base64,SGVsbG8=",
                "example.com/page",
                id="marker_inside_fragment",
            ),
            pytest.param(
                "https://example.com/image/jpeg?;base64,SGVsbG8=",
                "https://example.com/image/jpeg?;base64,SGVsbG8=",
                "../../example.com/image/jpeg%3F%3Bbase64,SGVsbG8=",
                "example.com/image/jpeg?;base64,SGVsbG8=",
                id="question_mark_before_marker",
            ),
            pytest.param(
                "https://example.com/image/;base64,SGVsbG8=",
                "https://example.com/image/;base64,SGVsbG8=",
                "../../example.com/image/%3Bbase64,SGVsbG8=",
                "example.com/image/;base64,SGVsbG8=",
                id="missing_subtype",
            ),
            pytest.param(
                "/image;base64,SGVsbG8=",
                "https://istmat.org/image;base64,SGVsbG8=",
                "../image%3Bbase64,SGVsbG8=",
                "istmat.org/image;base64,SGVsbG8=",
                id="no_subtype_segment",
            ),
            pytest.param(
                "https://example.com/image/jpeg/;base64,SGVsbG8=",
                "https://example.com/image/jpeg/;base64,SGVsbG8=",
                "../../example.com/image/jpeg/%3Bbase64,SGVsbG8=",
                "example.com/image/jpeg/;base64,SGVsbG8=",
                id="trailing_slash_before_marker",
            ),
            pytest.param(
                "https://example.com/image/jpeg%20;base64,SGVsbG8=",
                "https://example.com/image/jpeg%20;base64,SGVsbG8=",
                "../../example.com/image/jpeg%20%3Bbase64,SGVsbG8=",
                "example.com/image/jpeg ;base64,SGVsbG8=",
                id="invalid_mime_subtype",
            ),
            pytest.param(
                "https://example.com/text/plain;;base64,SGVsbG8=",
                "https://example.com/text/plain;;base64,SGVsbG8=",
                "../../example.com/text/plain%3B%3Bbase64,SGVsbG8=",
                "example.com/text/plain;;base64,SGVsbG8=",
                id="empty_mime_param",
            ),
            pytest.param(
                "https://example.com/image/jpeg;base64," + "A" * 200_000 + "!",
                "https://example.com/image/jpeg;base64," + "A" * 200_000 + "!",
                "../../example.com/image/jpeg%3Bbase64," + "A" * 200_000 + "%21",
                "example.com/image/jpeg;base64," + "A" * 200_000 + "!",
                id="large_200kb_invalid_payload",
            ),
            pytest.param(
                "mailto:image/jpeg;base64,SGVsbG8=",
                "mailto:image/jpeg;base64,SGVsbG8=",
                "mailto:image/jpeg;base64,SGVsbG8=",
                None,
                id="non_http_mailto_scheme",
            ),
            pytest.param(
                "blob:https://example.com/image/jpeg;base64,SGVsbG8=",
                "blob:https://example.com/image/jpeg;base64,SGVsbG8=",
                "blob:https://example.com/image/jpeg;base64,SGVsbG8=",
                None,
                id="non_http_blob_scheme",
            ),
            pytest.param(
                "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
                "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
                "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
                None,
                id="already_valid_data_url",
            ),
            pytest.param(
                "https://example.com/image/jpeg;base64",
                "https://example.com/image/jpeg;base64",
                "../../example.com/image/jpeg%3Bbase64",
                "example.com/image/jpeg;base64",
                id="no_comma_after_base64",
            ),
        ],
    )
    def test_negative_cases_not_rewritten_as_data(
        self,
        item_url: str,
        expected_absolute_url: str,
        expected_rewriten_url: str,
        expected_zim_path: str | None,
    ):
        rewriter = ArticleUrlRewriter(
            article_url=HttpUrl("https://istmat.org/node/42"),
        )
        assert rewriter(item_url, base_href=None) == RewriteResult(
            absolute_url=expected_absolute_url,
            rewriten_url=expected_rewriten_url,
            zim_path=(
                ZimPath(REPLAY_MARKER + expected_zim_path)
                if expected_zim_path
                else None
            ),
        )
