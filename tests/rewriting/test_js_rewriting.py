from collections.abc import Callable

import pytest

from zimscraperlib.rewriting.js import JsRewriter
from zimscraperlib.rewriting.url_rewriting import (
    REPLAY_MARKER,
    ArticleUrlRewriter,
    HttpUrl,
    ZimPath,
)

from .utils import ContentForTests


@pytest.fixture
def simple_js_rewriter(
    simple_url_rewriter_gen: Callable[[str], ArticleUrlRewriter],
) -> JsRewriter:
    return JsRewriter(
        url_rewriter=simple_url_rewriter_gen("http://www.example.com"),
        base_href=None,
        notify_js_module=None,
    )


@pytest.fixture(
    params=[
        "a = this;",
        "return this.location",
        'func(Function("return this"));',
        "'a||this||that",
        "(a,b,Q.contains(i[t], this))",
        "a = this.location.href; exports.Foo = Foo; /* export className */",
        "this.window=red",
        "aaa$   this.window=red",
    ]
)
def rewrite_this_js_content(request: pytest.FixtureRequest):
    content = request.param
    yield ContentForTests(
        input_=content,
        expected=content.replace(
            "this", "_____WB$wombat$check$this$function_____(this)"
        ),
    )


def test_this_js_rewrite(
    simple_js_rewriter: JsRewriter, rewrite_this_js_content: ContentForTests
):
    assert (
        simple_js_rewriter.rewrite(rewrite_this_js_content.input_str)
        == rewrite_this_js_content.expected_str
    )


@pytest.fixture(
    params=[
        "aaa.this.window=red",
        "aaa. this.window=red",
        "aaa.   this.window=red",
        "aaa.\nthis.window=red",
        "aaa.\n   this.window=red",
        "aaa$this.window=red",
        "a = this.color;",
        "return this.color",
        'func(Function("return this.color"));',
        "'a||this.color||that",
        "(a,b,Q.contains(i[t], this.color))",
        "a = this.color.href; exports.Foo = Foo; /* export className */",
    ]
)
def no_rewrite_this_js_content(request: pytest.FixtureRequest):
    content = request.param
    yield ContentForTests(input_=content)


def test_this_no_js_rewrite(
    simple_js_rewriter: JsRewriter, no_rewrite_this_js_content: ContentForTests
):
    assert (
        simple_js_rewriter.rewrite(no_rewrite_this_js_content.input_str)
        == no_rewrite_this_js_content.expected_str
    )


@pytest.mark.parametrize(
    "prefix",
    ["aaa", "aaa$"],
)
@pytest.mark.parametrize(
    "spaces",
    [0, 1, 2, 3, 4],
)
def test_this_js_rewrite_newline(
    simple_js_rewriter: JsRewriter, prefix: str, spaces: int
):
    # a "$" right before "this" only blocks the rewrite when directly adjacent (no
    # whitespace in between), so it does not block it here since a newline (and
    # possibly spaces) is always inserted between "$" and "this"
    padding = " " * spaces
    assert (
        simple_js_rewriter.rewrite(f"{prefix}\n{padding}this.window=red")
        == f"{prefix}\n{padding};_____WB$wombat$check$this$function_____(this)"
        ".window=red"
    )


def test_js_rewrite_bytes_inline(simple_js_rewriter: JsRewriter):
    assert (
        simple_js_rewriter.rewrite(b"a=123;\nb=456;", opts={"inline": True})
        == "a=123; b=456;"
    )


def test_js_rewrite_post_message(simple_js_rewriter: JsRewriter):
    # the script also gets the worker bootstrap, `postMessage` hinting at a worker
    # body (see test_worker_bootstrap_without_any_watched_global)
    assert simple_js_rewriter.rewrite(b"a.postMessage(").endswith(
        "a.__WB_pmw(self).postMessage("
    )


@pytest.mark.parametrize(
    "raw_js,expected",
    [
        pytest.param("x = eval; x(a);", "x = self.eval; x(a);", id="case1"),
        pytest.param(
            " eval(a)",
            " WB_wombat_runEval2((_______eval_arg, isGlobal) => { var ge = eval; "
            "return isGlobal ? ge(_______eval_arg) : eval(_______eval_arg); })"
            ".eval(this, (function() { return arguments })(),a)",
            id="case2",
        ),
        pytest.param(
            "$eval = eval; $eval(a);", "$eval = self.eval; $eval(a);", id="case3"
        ),
        pytest.param(
            "foo(a, eval(data));",
            "foo(a, WB_wombat_runEval2((_______eval_arg, isGlobal) => { var ge = eval; "
            "return isGlobal ? ge(_______eval_arg) : eval(_______eval_arg); })"
            ".eval(this, (function() { return arguments })(),data));",
            id="case4",
        ),
        pytest.param(
            "return(1, eval)(data);",
            "return WB_wombat_runEval2((_______eval_arg, isGlobal) => { var ge = eval; "
            "return isGlobal ? ge(_______eval_arg) : eval(_______eval_arg); })"
            ".eval(this, (function() { return arguments })(),data);",
            id="case5",
        ),
    ],
)
def test_js_rewrite_evals(simple_js_rewriter: JsRewriter, raw_js: str, expected: str):
    assert simple_js_rewriter.rewrite(raw_js) == expected


class WrappedTestContent(ContentForTests):
    def __init__(
        self,
        input_: str | bytes,
        expected: str | bytes | None = None,
        article_url: str = "https://kiwix.org",
        *,
        without: tuple[str, ...] = (),
        before: str = "",
        after: str = "",
    ) -> None:
        """``without`` names globals the script declares itself, so the wrapper
        must not declare them too; ``before`` and ``after`` are what the
        hoisting of the script's own top-level declarations adds around the
        block (see #329)."""
        super().__init__(input_=input_, expected=expected, article_url=article_url)
        self.expected = (
            before + self.wrap_script(self.expected_str, without=without) + after
        )

    @staticmethod
    def wrap_script(text: str, without: tuple[str, ...] = ()) -> str:
        """
        A small wrapper to help generate the expected content.

        JsRewriter must add this local definition around all js code (when we access on
        of the local varibles)
        """
        decls = "".join(
            f'let {name} = _____WB$wombat$assign$function_____("{name}");\n'
            for name in (
                "window",
                "globalThis",
                "self",
                "document",
                "location",
                "top",
                "parent",
                "frames",
                "opener",
            )
            if name not in without
        )
        return (
            # the worker bootstrap, prepended to every rewritten script;
            # SimpleUrlRewriter.get_document_uri returns "" so the statics'
            # URIs are empty here
            'if (typeof importScripts === "function" '
            '&& typeof document === "undefined"'
            " && !self.__wb_worker_setup_done) {\n"
            "self.__wb_worker_setup_done = true;\n"
            'importScripts("", "");\n'
            "if (self.wombatSetup && self.wombatSetup.initWombatWorker) "
            '{ self.wombatSetup.initWombatWorker({"path": "-/www.example.com/", '
            '"orig_host": "www.example.com", "orig_scheme": "http", '
            '"orig_url": "http://www.example.com"}); }\n'
            "}\n"
            "var _____WB$wombat$assign$function_____ = function(name) {return (self."
            "_wb_wombat && self._wb_wombat.local_init && self._wb_wombat.local_init"
            "(name)) || self[name]; };\n"
            "if (!self.__WB_pmw) { self.__WB_pmw = function(obj) { this.__WB_source ="
            " obj; return this; } }\n"
            "{\n"
            f"{decls}"
            "let arguments;\n"
            "\n"
            f"{text}"
            "\n"
            "\n"
            "}"
        )


@pytest.fixture(
    params=[
        WrappedTestContent(
            input_="location = http://example.com/",
            expected="location = ((self.__WB_check_loc && "
            "self.__WB_check_loc(location, argument"
            "s)) || {}).maybeHref = http://example.com/",
        ),
        WrappedTestContent(
            input_='location => "http://example.com/"',
            expected='location => "http://example.com/"',
        ),
        WrappedTestContent(
            input_=" location = http://example.com/2",
            expected=" location = ((self.__WB_check_loc && "
            "self.__WB_check_loc(location, arguments)) || {}).maybeHref = "
            "http://example.com/2",
        ),
        WrappedTestContent(input_="func(location = 0)", expected="func(location = 0)"),
        WrappedTestContent(input_="window.eval(a)", expected="window.eval(a)"),
        WrappedTestContent(
            input_="x = window.eval; x(a);", expected="x = window.eval; x(a);"
        ),
        WrappedTestContent(
            input_="this. location = 'http://example.com/'",
            expected="this. location = 'http://example.com/'",
        ),
        WrappedTestContent(
            input_="abc-location = http://example.com/",
            expected="abc-location = http://example.com/",
        ),
        WrappedTestContent(
            input_="func(location = 0)",
            expected="func(location = 0)",
        ),
        WrappedTestContent(
            input_="if (self.foo) { console.log('blah') }",
            expected="if (self.foo) { console.log('blah') }",
        ),
        WrappedTestContent(input_="window.x = 5", expected="window.x = 5"),
        # A script's own top-level declarations survive the block (#329):
        # `let` is declared before it and assigned inside, `const`, `class` and
        # `function` are hoisted out through a carrier and re-declared after it.
        WrappedTestContent(
            input_="""
            class A {}
            const B = 5;
            let C = 4;
            var D = 3;
            function E() {}
            async function* F() {}

            location = "http://example.com/2" """,
            expected="""
            class A {}
            const B = 5;
             C = 4;
            var D = 3;
            function E() {}
            async function* F() {}

            location = ((self.__WB_check_loc && """
            "self.__WB_check_loc(location, [])) || {}).maybeHref "
            """= "http://example.com/2" """
            "\n;self.___WB_hoist_A = A;\nself.___WB_hoist_B = B;\n"
            "self.___WB_hoist_E = E;\nself.___WB_hoist_F = F;\n",
            before="let C;\n",
            after=(
                "\nlet A = self.___WB_hoist_A; delete self.___WB_hoist_A;\n"
                "const B = self.___WB_hoist_B; delete self.___WB_hoist_B;\n"
                "var E = self.___WB_hoist_E; delete self.___WB_hoist_E;\n"
                "var F = self.___WB_hoist_F; delete self.___WB_hoist_F;\n"
            ),
        ),
        # Ensure these *don't* get rewritten
        WrappedTestContent(
            input_='function() { const location = "http://example.com/" }',
        ),
        WrappedTestContent(
            input_='function() { let location = "http://example.com/"; }',
        ),
        WrappedTestContent(
            input_="function() { const location = foo.location }",
        ),
        WrappedTestContent(
            input_="function() { const location = window.location }",
        ),
        # this. is still rewritten
        WrappedTestContent(
            input_="function() { const location = this.location; }",
            expected=(
                "function() { const location ="
                " _____WB$wombat$check$this$function_____(this).location; }"
            ),
        ),
        # The script declares its own `self`, so the wrapper must not declare
        # one as well: before #329 was fixed this produced `let self` twice in
        # the same block, which is a SyntaxError and killed the whole script.
        WrappedTestContent(
            input_=" var    self  ",
            expected=" let    self  ",
            without=("self",),
        ),
    ]
)
def rewrite_wrapped_content(request: pytest.FixtureRequest):
    yield request.param


def test_wrapped_rewrite(
    simple_js_rewriter: JsRewriter, rewrite_wrapped_content: WrappedTestContent
):
    assert (
        simple_js_rewriter.rewrite(rewrite_wrapped_content.input_str)
        == rewrite_wrapped_content.expected_str
    )


class ImportTestContent(ContentForTests):
    def __init__(
        self,
        input_: str | bytes,
        expected: str | bytes | None = None,
        article_url: str = "https://kiwix.org",
    ) -> None:
        super().__init__(input_=input_, expected=expected, article_url=article_url)
        self.article_url = "https://exemple.com/some/path/"
        self.expected = self.wrap_import(self.expected_str)

    @staticmethod
    # We want to import js stored in zim file as `_zim_static/__wb_module_decl.js`
    # (an unmarked ZimPath, not derived via normalize()) from the marked article path
    # for `https://exemple.com/some/path/`, i.e. `-/exemple.com/some/path/` (4
    # segments once REPLAY_MARKER is counted as one of them, since the two paths
    # don't share it as a common prefix here), so path is
    # `../../../../_zim_static/__wb_module_decl.js`
    def wrap_import(text: str) -> str:
        """
        A small wrapper to help us generate the expected content for modules.

        JsRewriter must add this import line at beginning of module codes (when code
        contains `import` or `export`)
        """
        return (
            "import { window, globalThis, self, document, location, top, parent, "
            'frames, opener } from "../../../../_zim_static/__wb_module_decl.js";\n'
            f"{text}"
        )


@pytest.fixture(
    params=[
        # import rewrite
        ImportTestContent(
            input_="""import "foo";

a = this.location""",
            expected="""import "foo";

a = _____WB$wombat$check$this$function_____(this).location""",
        ),
        # import/export module rewrite
        ImportTestContent(
            input_="""a = this.location

export { a };
""",
            expected="""a = _____WB$wombat$check$this$function_____(this).location

export { a };
""",
        ),
        # export const/let/var/function/async function/* are also module markers
        # (#387 - EXPORT_RX used to only recognize `export {...}`, `export default`
        # and `export class`)
        ImportTestContent(
            input_="""a = this.location

export const b = 1;
""",
            expected="""a = _____WB$wombat$check$this$function_____(this).location

export const b = 1;
""",
        ),
        ImportTestContent(
            input_="""a = this.location

export let b = 1;
""",
            expected="""a = _____WB$wombat$check$this$function_____(this).location

export let b = 1;
""",
        ),
        ImportTestContent(
            input_="""a = this.location

export var b = 1;
""",
            expected="""a = _____WB$wombat$check$this$function_____(this).location

export var b = 1;
""",
        ),
        ImportTestContent(
            input_="""a = this.location

export function b() {}
""",
            expected="""a = _____WB$wombat$check$this$function_____(this).location

export function b() {}
""",
        ),
        ImportTestContent(
            input_="""a = this.location

export async function b() {}
""",
            expected="""a = _____WB$wombat$check$this$function_____(this).location

export async function b() {}
""",
        ),
        ImportTestContent(
            input_="""a = this.location

export * from "./other.js";
""",
            expected="""a = _____WB$wombat$check$this$function_____(this).location

export * from "./other.js";
""",
        ),
        # rewrite import same line
        ImportTestContent(
            input_='import{A, B} from "https://example.com/";'
            'import{C, D} from "https://example.org"',
            expected='import{A, B} from "../../../example.com/";'
            'import{C, D} from "../../../example.org/"',
        ),
        # rewrite import / export same line
        ImportTestContent(
            input_='import{A, B} from "https://example.com/";'
            'export{C, D} from "/another/path/to/file"',
            expected='import{A, B} from "../../../example.com/";'
            'export{C, D} from "../../another/path/to/file"',
        ),
        # rewrite ESM module import
        ImportTestContent(
            input_='import "https://example.com/file.js"',
            expected='import "../../../example.com/file.js"',
        ),
        ImportTestContent(
            input_='''
import {A, B}
 from
 "https://example.com/file.js"''',
            expected='''
import {A, B}
 from
 "../../../example.com/file.js"''',
        ),
        ImportTestContent(
            input_="""
import * from "https://example.com/file.js"
import A from "http://example.com/path/file2.js";

import {C, D} from "./abc.js";
import {X, Y} from "../parent.js";
import {E, F, G} from "/path.js";
import { Z } from "../../../path.js";

B = await import(somefile);

class X {
  import(a, b, c) {
    await import (somefile);
  }
}
""",
            expected="""
import * from "../../../example.com/file.js"
import A from "../../../example.com/path/file2.js";

import {C, D} from "./abc.js";
import {X, Y} from "../parent.js";
import {E, F, G} from "../../path.js";
import { Z } from "../../path.js";

B = await ____wb_rewrite_import__(import.meta.url, somefile);

class X {
  import(a, b, c) {
    await ____wb_rewrite_import__ (import.meta.url, somefile);
  }
}
""",
        ),
        ImportTestContent(
            input_='import"import.js";import{A, B, C} from"test.js";(function() => '
            '{ frames[0].href = "/abc"; })',
            expected='import"import.js";import{A, B, C} from"test.js";(function() => '
            '{ frames[0].href = "/abc"; })',
        ),
        ImportTestContent(
            input_="""a = location

export{ a, $ as b};
""",
            expected="""a = location

export{ a, $ as b};
""",
        ),
    ]
)
def rewrite_import_content(request: pytest.FixtureRequest):
    yield request.param


def test_import_rewrite_module_detect(rewrite_import_content: ImportTestContent):
    url_rewriter = ArticleUrlRewriter(
        article_url=HttpUrl(rewrite_import_content.article_url)
    )
    assert (
        JsRewriter(
            url_rewriter=url_rewriter, base_href=None, notify_js_module=None
        ).rewrite(rewrite_import_content.input_str)
        == rewrite_import_content.expected_str
    )


def test_import_rewrite_force_module(rewrite_import_content: ImportTestContent):
    url_rewriter = ArticleUrlRewriter(
        article_url=HttpUrl(rewrite_import_content.article_url)
    )
    assert (
        JsRewriter(
            url_rewriter=url_rewriter, base_href=None, notify_js_module=None
        ).rewrite(rewrite_import_content.input_str, opts={"isModule": True})
        == rewrite_import_content.expected_str
    )


# Check that forcing isModule to False works as expected
def test_import_rewrite_force_not_module(simple_js_rewriter: JsRewriter):
    assert (
        simple_js_rewriter.rewrite("""import "foo";""", opts={"isModule": False})
        == """import "foo";"""
    )


@pytest.fixture(
    params=[
        "return this.abc",
        "return this object",
        "a = 'some, this object'",
        "{foo: bar, this: other}",
        "this.$location = http://example.com/",
        "this.  $location = http://example.com/",
        "this. _location = http://example.com/",
        "this. alocation = http://example.com/",
        ",eval(a)",
        "this.$eval(a)",
        "x = $eval; x(a);",
        "static eval(a,b){ }",
        "function eval(a,b){ }",
        "} eval(a,b){ }",
        "obj = { eval : 1 }",
        "x = obj.eval",
        "x = obj.eval(a)",
        "x = obj._eval(a)",
        "x = obj.$eval(a)",
        "if (a.self.foo) { console.log('blah') }",
        "a.window.x = 5",
        "simport(5);",
        "import(e) {",
        "a.import(5);",
        "$import(5);",
        "async import(val) { ... }",
        """function blah() {
  const text = "text: import a from B.js";
}
""",
        """function blah() {
  const text = `
import a from "https://example.com/B.js"
`;
}

""",
        """"use strict";(function() {
    const text = `
export { a };
`;
  })
""",
        "let a = 7; var b = 5; const foo = 4;\n\n",
    ]
)
def no_rewrite_js_content(request: pytest.FixtureRequest):
    yield request.param


def test_no_rewrite(simple_js_rewriter: JsRewriter, no_rewrite_js_content: str):
    assert simple_js_rewriter.rewrite(no_rewrite_js_content) == no_rewrite_js_content


@pytest.mark.parametrize(
    "js_src,expected_js_module_path",
    [
        ("./my-module-script.js", "kiwix.org/my_folder/my-module-script.js"),
        ("../my-module-script.js", "kiwix.org/my-module-script.js"),
        ("../../../my-module-script.js", "kiwix.org/my-module-script.js"),
        ("/my-module-script.js", "kiwix.org/my-module-script.js"),
        ("//myserver.com/my-module-script.js", "myserver.com/my-module-script.js"),
        (
            "https://myserver.com/my-module-script.js",
            "myserver.com/my-module-script.js",
        ),
    ],
)
def test_js_rewrite_nested_module_detected(js_src: str, expected_js_module_path: str):

    js_modules: list[ZimPath] = []

    def custom_notify(zim_path: ZimPath):
        js_modules.append(zim_path)

    url_rewriter = ArticleUrlRewriter(
        article_url=HttpUrl("http://kiwix.org/my_folder/my_article.html")
    )

    JsRewriter(
        url_rewriter=url_rewriter, base_href=None, notify_js_module=custom_notify
    ).rewrite(f'import * from "{js_src}"', opts={"isModule": True})

    assert len(js_modules) == 1
    assert js_modules[0].value == REPLAY_MARKER + expected_js_module_path


# Marker string present in the test fixtures below, matching the one real
# chunk this patch targets (customElements.define("interactive-example"...).
MDN_MARKER = 'customElements.define("interactive-example",X)'


def _rewrite_as(url: str, text: str) -> str:
    return JsRewriter(
        url_rewriter=ArticleUrlRewriter(article_url=HttpUrl(url)),
        base_href=None,
        notify_js_module=None,
    ).rewrite(text)


def test_mdn_permalink_patch_applies_on_mdn_host():
    text = f'{MDN_MARKER};x=<mdn-play-runner foo="bar"></mdn-play-runner>;'
    result = _rewrite_as("https://developer.mozilla.org/static/client/x.js", text)
    assert "<mdn-play-runner permalink foo=" in result


def test_mdn_permalink_patch_does_not_apply_on_other_hosts():
    # Same content, same marker, different host: must NOT be patched. This is
    # the whole point of gating SITE_JS_PATCHES by exact hostname.
    text = f'{MDN_MARKER};x=<mdn-play-runner foo="bar"></mdn-play-runner>;'
    result = _rewrite_as("https://example.com/static/client/x.js", text)
    assert "permalink" not in result
    assert result == text


def test_mdn_permalink_patch_does_not_apply_on_lookalike_hosts():
    # Hostname match must be exact, not a substring/prefix/suffix match, so a
    # completely unrelated host that merely contains "developer.mozilla.org"
    # as a substring is never affected.
    text = f'{MDN_MARKER};x=<mdn-play-runner foo="bar"></mdn-play-runner>;'
    for url in [
        "https://developer.mozilla.org.evil.example/static/client/x.js",
        "https://notdeveloper.mozilla.org/static/client/x.js",
        "https://developer.mozilla.org.example.com/static/client/x.js",
    ]:
        result = _rewrite_as(url, text)
        assert "permalink" not in result, url


def test_mdn_permalink_patch_requires_marker():
    # Right host, but the file doesn't define <interactive-example> (e.g.
    # this is <mdn-live-sample-result>'s own chunk, which already always
    # sets `permalink` itself): the patch must not touch unrelated chunks
    # that merely happen to also mention <mdn-play-runner>.
    text = 'x=<mdn-play-runner foo="bar"></mdn-play-runner>;'
    result = _rewrite_as("https://developer.mozilla.org/static/client/x.js", text)
    assert result == text


def test_mdn_permalink_patch_does_not_touch_closing_tag_or_css_selector():
    text = (
        f"{MDN_MARKER};"
        '<mdn-play-runner foo="bar"></mdn-play-runner>'
        ".template-console mdn-play-runner{display:none}"
    )
    result = _rewrite_as("https://developer.mozilla.org/static/client/x.js", text)
    assert result.count("permalink") == 1
    assert "</mdn-play-runner permalink>" not in result
    assert "mdn-play-runner{display:none}" in result


def test_worker_bootstrap_sets_wombat_up_in_worker_scope(
    simple_js_rewriter: JsRewriter,
):
    """A standalone script carries the bootstrap that makes it work as a worker.

    wombat.js is set up by a page's head insert, which a worker never runs, so
    without this a rewritten worker gets no URL rewriting at all and its
    fetch/importScripts/Request calls look for original URLs that are not in
    the ZIM.
    """
    rewritten = simple_js_rewriter.rewrite("self.a = this;")
    assert rewritten.startswith('if (typeof importScripts === "function"')
    # guarded on worker scope, so it is a no-op in a page
    assert '&& typeof document === "undefined"' in rewritten
    # and idempotent, since a worker may importScripts another rewritten script
    assert "!self.__wb_worker_setup_done" in rewritten
    assert "self.wombatSetup.initWombatWorker(" in rewritten
    # the worker's own original URL, which only the rewriter knows
    assert '"orig_url": "http://www.example.com"' in rewritten


def test_worker_bootstrap_absent_from_inline_js(
    simple_url_rewriter_gen: Callable[[str], ArticleUrlRewriter],
):
    """Inline JS can never be a worker body, so it must not carry the bootstrap.

    A worker is always loaded from a URL; prepending the bootstrap to every
    `<script>` body and every `onxxx` attribute would be pure bloat.
    """
    rewriter = JsRewriter(
        url_rewriter=simple_url_rewriter_gen("http://www.example.com"),
        base_href=None,
        notify_js_module=None,
        inline=True,
    )
    rewritten = rewriter.rewrite("self.a = this;")
    assert "importScripts" not in rewritten
    assert "initWombatWorker" not in rewritten
    # the rest of the prelude is still there
    assert "_____WB$wombat$assign$function_____" in rewritten


def test_worker_bootstrap_without_any_watched_global(
    simple_js_rewriter: JsRewriter,
):
    """A worker body naming none of the watched globals is still set up.

    A classic worker loading a stored script only has to call `fetch()` and
    answer through `postMessage()`, so it never mentions `self`, `globalThis` or
    `location`: tying the bootstrap to the globals prelude left it stored with no
    rewriting at all (openzim/warc2zim#524 01e,
    openzim/python-scraperlib#436).
    """
    text = (
        'fetch("https://example.com/payload.txt")'
        ".then((response) => response.text())"
        ".then((text) => postMessage(text));"
    )
    rewritten = simple_js_rewriter.rewrite(text)
    assert rewritten.startswith('if (typeof importScripts === "function"')
    assert "_____WB$wombat$assign$function_____" not in rewritten
    assert rewritten.endswith("}\n" + text)


def test_worker_bootstrap_absent_from_inline_js_with_a_worker_hint(
    simple_url_rewriter_gen: Callable[[str], ArticleUrlRewriter],
):
    """An inline script hinting at a worker is still not a worker body."""
    rewriter = JsRewriter(
        url_rewriter=simple_url_rewriter_gen("http://www.example.com"),
        base_href=None,
        notify_js_module=None,
        inline=True,
    )
    text = 'fetch("/x").then(() => postMessage(1));'
    rewritten = rewriter.rewrite(text)
    assert "importScripts" not in rewritten
    assert "initWombatWorker" not in rewritten
    assert rewritten == text


def test_worker_bootstrap_absent_from_a_module(simple_js_rewriter: JsRewriter):
    """A module worker cannot importScripts, so the bootstrap is not emitted."""
    rewritten = simple_js_rewriter.rewrite('import { a } from "./a.js";\nfetch(a);')
    assert rewritten.startswith("import { ")
    assert "importScripts" not in rewritten


def test_worker_bootstrap_forced_by_is_worker_hint(
    simple_url_rewriter_gen: Callable[[str], ArticleUrlRewriter],
):
    """An explicit worker hint bootstraps even with no globals and no heuristic."""
    rewriter = JsRewriter(
        url_rewriter=simple_url_rewriter_gen("http://www.example.com"),
        base_href=None,
        notify_js_module=None,
        is_worker=True,
    )
    text = "console.log('worker without watched globals or hints');"
    rewritten = rewriter.rewrite(text)
    assert rewritten.startswith('if (typeof importScripts === "function"')
    assert "initWombatWorker" in rewritten
    assert rewritten.endswith("}\n" + text)
    assert "_____WB$wombat$assign$function_____" not in rewritten


def test_worker_bootstrap_suppressed_when_known_not_worker(
    simple_url_rewriter_gen: Callable[[str], ArticleUrlRewriter],
):
    """A known non-worker script is left alone even if it matches heuristics."""
    rewriter = JsRewriter(
        url_rewriter=simple_url_rewriter_gen("http://www.example.com"),
        base_href=None,
        notify_js_module=None,
        is_worker=False,
    )
    text = 'fetch("https://example.com/payload.txt").then((r) => postMessage(r));'
    rewritten = rewriter.rewrite(text)
    assert "importScripts" not in rewritten
    assert "initWombatWorker" not in rewritten
    assert rewritten == text


def test_worker_bootstrap_suppressed_for_globals_script_known_not_worker(
    simple_url_rewriter_gen: Callable[[str], ArticleUrlRewriter],
):
    """Known non-worker suppresses bootstrap even when globals wrapping applies."""
    rewriter = JsRewriter(
        url_rewriter=simple_url_rewriter_gen("http://www.example.com"),
        base_href=None,
        notify_js_module=None,
        is_worker=False,
    )
    rewritten = rewriter.rewrite("location.href = '/x';")
    assert "_____WB$wombat$assign$function_____" in rewritten
    assert "importScripts" not in rewritten
    assert "initWombatWorker" not in rewritten
