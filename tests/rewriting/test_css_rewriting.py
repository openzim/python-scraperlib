from textwrap import dedent

import pytest

from zimscraperlib.rewriting.css import CssRewriter
from zimscraperlib.rewriting.url_rewriting import ArticleUrlRewriter, HttpUrl

from .utils import ContentForTests


@pytest.fixture(
    params=[
        ContentForTests(input_=b"p { color: red; }"),
        ContentForTests(input_=b"p {\n color: red;\n}"),
        ContentForTests(input_=b"p { background: blue; }"),
        ContentForTests(input_=b"p { background: rgb(15, 0, 52); }"),
        ContentForTests(
            input_=b"/* See bug issue at http://exemple.com/issue/link */ "
            b"p { color: blue; }"
        ),
        ContentForTests(
            input_=b"p { width= } div { background: url(http://exemple.com/img.png)}",
            expected=b"p { width= } div { background: url(../exemple.com/img.png)}",
        ),
        ContentForTests(
            input_=b"p { width= } div { background: url('http://exemple.com/img.png')}",
            expected=b'p { width= } div { background: url("../exemple.com/img.png")}',
        ),
        ContentForTests(
            input_=b'p { width= } div { background: url("http://exemple.com/img.png")}',
            expected=b'p { width= } div { background: url("../exemple.com/img.png")}',
        ),
    ]
)
def no_rewrite_content(request: pytest.FixtureRequest):
    yield request.param


def test_no_rewrite(no_rewrite_content: ContentForTests):
    assert (
        CssRewriter(
            ArticleUrlRewriter(
                article_url=HttpUrl(f"http://{no_rewrite_content.article_url}")
            ),
            base_href=None,
        ).rewrite(no_rewrite_content.input_bytes)
        == no_rewrite_content.expected_bytes.decode()
    )


def test_no_rewrite_str():
    test_css = "p {\n color: red;\n}"
    assert (
        CssRewriter(
            ArticleUrlRewriter(article_url=HttpUrl("http://kiwix.org")),
            base_href=None,
        ).rewrite(test_css)
        == test_css
    )


@pytest.fixture(
    params=[
        ContentForTests(input_='"border:'),
        ContentForTests(input_="border: solid 1px #c0c0c0; width= 100%"),
        # Despite being invalid, tinycss parse it as "width" property without value.
        ContentForTests(input_="width:", expected="width:;"),
        ContentForTests(
            input_="border-bottom-width: 1px;border-bottom-color: #c0c0c0;w"
        ),
        ContentForTests(
            input_='background: url("http://exemple.com/foo.png"); width=',
            expected='background: url("../exemple.com/foo.png"); width=',
        ),
    ]
)
def invalid_content_inline_with_fallback(request: pytest.FixtureRequest):
    yield request.param


def test_invalid_css_inline_with_fallback(
    invalid_content_inline_with_fallback: ContentForTests,
):
    assert (
        CssRewriter(
            ArticleUrlRewriter(
                article_url=HttpUrl(
                    f"http://{invalid_content_inline_with_fallback.article_url}"
                )
            ),
            base_href=None,
        ).rewrite_inline(invalid_content_inline_with_fallback.input_str)
        == invalid_content_inline_with_fallback.expected_str
    )


@pytest.fixture(
    params=[
        ContentForTests(input_='"border:', expected=""),
        ContentForTests(
            input_="border: solid 1px #c0c0c0; width= 100%",
            expected="border: solid 1px #c0c0c0; ",
        ),
        # Despite being invalid, tinycss parse it as "width" property without value.
        ContentForTests(input_="width:", expected="width:;"),
        ContentForTests(
            input_="border-bottom-width: 1px;border-bottom-color: #c0c0c0;w",
            expected="border-bottom-width: 1px;border-bottom-color: #c0c0c0;",
        ),
        ContentForTests(
            input_='background: url("http://exemple.com/foo.png"); width=',
            expected='background: url("../exemple.com/foo.png"); ',
        ),
    ]
)
def invalid_content_inline_no_fallback(request: pytest.FixtureRequest):
    yield request.param


def test_invalid_css_inline_no_fallback(
    invalid_content_inline_no_fallback: ContentForTests,
):
    assert (
        CssRewriter(
            ArticleUrlRewriter(
                article_url=HttpUrl(
                    f"http://{invalid_content_inline_no_fallback.article_url}"
                )
            ),
            base_href=None,
            remove_errors=True,
        ).rewrite_inline(invalid_content_inline_no_fallback.input_str)
        == invalid_content_inline_no_fallback.expected_str
    )


@pytest.fixture(
    params=[
        # Tinycss parse `"border:}` as a string with an unexpected eof in string.
        # At serialization, tiny try to recover and close the opened rule
        ContentForTests(input_=b'p {"border:}', expected=b'p {"border:}}'),
        ContentForTests(input_=b'"p {border:}'),
        ContentForTests(input_=b"p { border: solid 1px #c0c0c0; width= 100% }"),
        ContentForTests(input_=b"p { width: }"),
        ContentForTests(
            input_=b"p { border-bottom-width: 1px;border-bottom-color: #c0c0c0;w }"
        ),
        ContentForTests(
            input_=b'p { background: url("http://exemple.com/foo.png"); width= }',
            expected=b'p { background: url("../exemple.com/foo.png"); width= }',
        ),
    ]
)
def invalid_content(request: pytest.FixtureRequest):
    yield request.param


def test_invalid_cssl(invalid_content: ContentForTests):
    assert (
        CssRewriter(
            ArticleUrlRewriter(
                article_url=HttpUrl(f"http://{invalid_content.article_url}")
            ),
            base_href=None,
        ).rewrite(invalid_content.input_bytes)
        == invalid_content.expected_bytes.decode()
    )


def test_rewrite():
    content = b"""
/* A comment with a link : http://foo.com */
@import url(//fonts.googleapis.com/icon?family=Material+Icons);

p, input {
    color: rbg(1, 2, 3);
    background: url('http://kiwix.org/super/img');
    background-image:url('http://exemple.com/no_space_before_url');
}

@font-face {
    src: url(https://f.gst.com/s/qa/v31/6xKtdSZaE8KbpRA_hJFQNcOM.woff2) format('woff2');
}

@media only screen and (max-width: 40em) {
    p, input {
        background-image:url(data:image/png;base64,FooContent);
    }
}"""

    expected = """
    /* A comment with a link : http://foo.com */
    @import url(../fonts.googleapis.com/icon%3Ffamily=Material%20Icons);

    p, input {
        color: rbg(1, 2, 3);
        background: url("super/img");
        background-image:url("../exemple.com/no_space_before_url");
    }

    @font-face {
        src: url(../f.gst.com/s/qa/v31/6xKtdSZaE8KbpRA_hJFQNcOM.woff2) format("woff2");
    }

    @media only screen and (max-width: 40em) {
        p, input {
            background-image:url(data:image/png;base64,FooContent);
        }
    }"""
    expected = dedent(expected)

    assert (
        CssRewriter(
            ArticleUrlRewriter(article_url=HttpUrl("http://kiwix.org/article")),
            base_href=None,
        ).rewrite(content)
        == expected
    )


@pytest.mark.parametrize(
    "css",
    [
        r'.test { content="\e123" }',
        r'.test { content: "\e123" }',
        r'.test::before { content: "\f101" }',
        r'.test::before { content: "\e123\e124" }',
        r'.test::before { content: "a\"b\\c" }',
        r'.test { content: "\A " }',
        r'.test { content: "\D " }',
        r'.test { content: "\C " }',
        r'.test { content: "\e123a" }',
        r'.test { content: "a\\" }',
        '"',
    ],
)
def test_escaped_chars_are_kept(css: str):
    rewriter = CssRewriter(
        ArticleUrlRewriter(article_url=HttpUrl("http://kiwix.org/")),
        base_href=None,
    )
    assert rewriter.rewrite(css) == css


@pytest.mark.parametrize(
    "css, expected",
    [
        (r'.test { content: "\e123 a" }', r'.test { content: "\e123 a" }'),
        (r'.test { content: "\e123 x" }', r'.test { content: "\e123x" }'),
        (r'.test { content: "\e123  x" }', r'.test { content: "\e123  x" }'),
    ],
)
def test_escaped_chars_separator(css: str, expected: str):
    rewriter = CssRewriter(
        ArticleUrlRewriter(article_url=HttpUrl("http://kiwix.org/")),
        base_href=None,
    )
    assert rewriter.rewrite(css) == expected


def test_escaped_chars_and_url_rewriting():
    rewriter = CssRewriter(
        ArticleUrlRewriter(article_url=HttpUrl("http://kiwix.org/")),
        base_href=None,
    )
    assert (
        rewriter.rewrite(
            r'.a { content: "\e123"; background: url(http://exemple.com/img.png) }'
        )
        == r'.a { content: "\e123"; background: url(../exemple.com/img.png) }'
    )


def test_unterminated_string_ending_in_escaped_quote():
    rewriter = CssRewriter(
        ArticleUrlRewriter(article_url=HttpUrl("http://kiwix.org/")),
        base_href=None,
    )
    assert (
        rewriter.rewrite(r'.test { content: "unterminated\" }')
        == r'.test { content: "unterminated\" }}'
    )


@pytest.mark.parametrize(
    "input_css, expected_css",
    [
        pytest.param(
            "p { background: url(image/png;base64,iVBORw0KGgo=); }",
            "p { background: url(data:image/png;base64,iVBORw0KGgo=); }",
            id="unquoted_relative_base64",
        ),
        pytest.param(
            'p { background: url("image/png;base64,iVBORw0KGgo="); }',
            'p { background: url("data:image/png;base64,iVBORw0KGgo="); }',
            id="quoted_relative_base64",
        ),
        pytest.param(
            "p { background: "
            "url('https://istmat.org/node/image/jpeg;base64,/9j/4AAQSkZJRg=='); }",
            'p { background: url("data:image/jpeg;base64,/9j/4AAQSkZJRg=="); }',
            id="quoted_http_resolved_base64",
        ),
        pytest.param(
            "p { background: url(data://image/png;base64,iVBORw0KGgo=); }",
            "p { background: url(data:image/png;base64,iVBORw0KGgo=); }",
            id="data_double_slash_base64",
        ),
        pytest.param(
            'p { background: url("image/png;base64,iVBOR w0KG go="); }',
            'p { background: url("data:image/png;base64,iVBORw0KGgo="); }',
            id="whitespace_in_base64",
        ),
        pytest.param(
            "p { width= } div { background: url(image/png;base64,iVBORw0KGgo=)}",
            "p { width= } div { background: url(data:image/png;base64,iVBORw0KGgo=)}",
            id="fallback_regex_rewriter_base64",
        ),
    ],
)
def test_css_recover_missing_data_prefix(input_css: str, expected_css: str):
    assert (
        CssRewriter(
            ArticleUrlRewriter(article_url=HttpUrl("https://istmat.org/node/42")),
            base_href=None,
        ).rewrite(input_css)
        == expected_css
    )
