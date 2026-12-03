"""URL rewriting tools

This module is about url and entry path rewriting.

The global scheme is the following:

Entries are stored in the ZIM file using their decoded fully decoded path:
- The full path is the full url without the scheme, username, password, port, fragment
 (ie : "<host>/<path>(?<query_string)"). See documentation of the `normalize` function
 for more details.
- urldecoded: the path itself must not be urlencoded or it would conflict with ZIM
  specification and readers won't be able to retrieve it, some parts (e.g. querystring)
  might be absorbed by a web server, ...
  . This is valid : "foo/part with space/bar?key=value"
  . This is NOT valid : "foo/part%20with%20space/bar%3Fkey%3Dvalue"
- the one exception is a percent-encoded `/` (`%2F`) in the path: it is kept encoded
  (as `%2F`, uppercase) instead of being decoded to a literal `/`, because decoding it
  would make it indistinguishable from an actual path separator. Without this
  exception, two genuinely different resources would normalize to the same ZIM path:
  "/foo%2Fbar" (one segment, containing a literal `/`) and "/foo/bar" (two segments)
  are both valid ZIM paths on their own, but they must stay distinct, as
  "foo%2Fbar" and "foo/bar" respectively, instead of both becoming "foo/bar"
- even having multiple ? in a ZIM path is valid
  . This is valid :
    "foo/part/file with ? and +?who=Chip&Dale&question=It there any + here?"
  . This is NOT valid :
    "foo/part/file with %3F and +?who=Chip%26Dale&quer=Is%20there%20any%20%2B%20here%3F"
- space in query string must be stored as ` `, not `%2B`, `%20` or `+`, the `+` in a ZIM
  path means a `%2B in web resource (HTML document, ...):
  . This is valid : "foo/part/file?question=Is there any + here?"
  . This is NOT valid : "foo/part/file?question%3DIs%20there%20any%20%2B%20here%3F"

Every ZIM path produced by `normalize` is prefixed with the constant `REPLAY_MARKER`
(`"-/"`), e.g. "example.com/foo" becomes "-/example.com/foo". wombat.js computes its
own replay-prefix ("wb_rel_prefix") by subtracting the serving origin from the full URL
of the page being served; when a ZIM is served with no extra "collection" path segment
(e.g. a bare `kiwix.app/<path>`), that subtraction used to leave an empty or single-`/`
prefix, which degenerates a regex used by wombat.js's `innerHTML`/`outerHTML` getters
into matching (and deleting) any `/text/` span anywhere in the page (reported as
openzim/zimit#589). The marker guarantees that prefix can never again be empty or
trivial, by construction. `-` was chosen because it is never percent-encoded by `quote`/
`encodeURIComponent` (unlike e.g. `:`, which some servers percent-encode in a redirect's
`Location` header, defeating the marker's purpose) and a hostname can never start with
one, but a single `-` alone would not be enough: wombat's regex is
`wb_rel_prefix + '[^/]+/'`, and without the trailing `/` the resulting `/-[^/]+/` is
still common enough in ordinary text (e.g. `/-1/`, `/-webkit-x/`) to misfire the same
way. A `ZimPath` may also be built directly from an unmarked value (see
`ZimPath.check_validity`), so the marker is never assumed when reading a `ZimPath` back,
only ever added by `normalize` itself.

A ZIM path must never contain a `.` or `..` path segment: per RFC 3986 these
"dot-segments" are resolved away by any URI consumer (including the reader turning a
relative link back into an absolute one), so a literal `.` or `..` coming from the
original URL (typically folded into the path from a querystring, see below) would
either disappear or be misinterpreted as a navigation instruction instead of being
kept as a literal entry name. Such segments are therefore escaped by prefixing them
with a `_`, e.g. path `a/../b` becomes `a/_../b`. This only applies to segments that
are exactly zero or more `_` followed by exactly `.` or `..`; look-alikes such as
`a/foo../b` or `a/..foo/b` are left untouched since they are not dot-segments. A
segment that is already of this escaped form in the original URL (e.g. a literal `_.`
or `_..` segment) is escaped the same way, with one more leading `_`, so it never
collides with the escaped form of an actual dot-segment: `.` becomes `_.`, a literal
`_.` becomes `__.`, a literal `__.` becomes `___.`, and so on (the same ladder applies
to `..`: `_..` becomes `__..`, a literal `__..` becomes `___..`, and so on).

On top of that, fuzzy rules are applied on the ZIM path:
For instance a path "https://www.youtube.com/youtubei/v1/foo/baz/things?key=value
&other_key=other_value&videoId=xxxx&yet_another_key=yet_another_value"
is transformed to "youtube.fuzzy.replayweb.page/youtubei/v1/foo/baz/things?videoId=xxxx"
by slightly simplifying the path and keeping only the usefull arguments in the
querystring.

When rewriting documents (HTML, CSS, JS, ...), every time we find a URI to rewrite we
start by resolving it into an absolute URL (based on the containing document absolute
URI), applying the transformation to compute the corresponding ZIM path and we
url-encode the whole ZIM path, so that readers will have one single blob to process,
url-decode and find corresponding ZIM entry. Only '/', '=' and ',' are considered safe
and not url-encoded. '=' and ',' are kept unencoded because some sites (e.g. YouTube)
embed scripts that parse their own script URL and expect these characters to appear
literally in it.

`ArticleUrlRewriter.denormalize` is the best-effort reverse of `normalize`
(reconstructing a plausible, not guaranteed exact, original URL from a ZIM path),
used by wombat.js's `extractOriginalURL` hook for cases (CSS `url()` reads,
`document.referrer`, dynamically created elements, ...) where no server-side-recorded
original value is available to fall back on.
"""

import re
from dataclasses import dataclass
from typing import ClassVar
from urllib.parse import (
    quote,
    unquote,
    urlsplit,
    urlunsplit,
    uses_relative,
)

import idna

from zimscraperlib import logger
from zimscraperlib.rewriting.rules import DEFUZZY_RULES, FUZZY_RULES


@dataclass
class AdditionalRule:
    match: re.Pattern[str]
    replace: str


COMPILED_FUZZY_RULES = [
    AdditionalRule(match=re.compile(rule["pattern"]), replace=rule["replace"])
    for rule in FUZZY_RULES
]

COMPILED_DEFUZZY_RULES = [
    AdditionalRule(match=re.compile(rule["pattern"]), replace=rule["replace"])
    for rule in DEFUZZY_RULES
]

# A constant marker prepended to every ZIM path by `normalize()`. It gives wombat.js a
# non-empty, non-degenerate path segment to compute its own replay-prefix detection
# from (see `ArticleUrlRewriter.normalize` for the full rationale), fixing a case where
# a ZIM served with no extra "collection" path segment (e.g. bare `kiwix.app/<path>`)
# made wombat.js's `wb_rel_prefix` degenerate to `''`/`'/'`, corrupting any
# `innerHTML`/`outerHTML` read on the page (webrecorder/wombat, reported as
# openzim/zimit#589). Kept deliberately short (`-` is never percent-encoded, unlike
# e.g. `:`) but not shorter: the trailing `/` is load-bearing, see `normalize`'s
# docstring for why a bare `-` would not be enough.
REPLAY_MARKER = "-/"

_ENCODED_SLASH_RX = re.compile(r"%2f", re.IGNORECASE)


def _unquote_path(path: str) -> str:
    """Unquote a path, keeping a percent-encoded '/' (`%2F`) encoded

    Unlike a plain `unquote(path)`, an encoded `/` is left encoded (normalized to
    uppercase `%2F`) instead of being decoded to a literal `/`, so that it stays
    distinguishable from an actual path separator: decoding it would otherwise
    collide two genuinely different resources into the same ZIM path, e.g.
    "/foo%2Fbar" (one segment, containing a literal `/`) and "/foo/bar" (two
    segments) would otherwise both become "foo/bar".

    The path is split on the still-encoded `%2F` occurrences first, and each piece
    is unquoted independently, rather than decoding everything except `%2F` in a
    single pass. `%2F` being a fixed-width, ASCII-only percent-triplet, splitting on
    it this way can never cut into a different, multi-byte percent-encoded
    sequence, so each piece is always a complete, independently decodable run.
    """
    return "%2F".join(unquote(part) for part in _ENCODED_SLASH_RX.split(path))


def _requote_path(path: str) -> str:
    """Requote a decoded ZIM path, keeping a literal '%2F' run unescaped

    Inverse of `_unquote_path`: splits on the still-literal, uppercase `%2F` runs
    `_unquote_path` leaves behind (representing an originally-percent-encoded `/`
    within a single path segment) and `quote`s everything else, so that a literal
    `%2F` run is passed through as-is (it is already valid percent-encoding, meaning
    an encoded slash) while any other character `_unquote_path` decoded (including a
    literal `%` coming from an original `%25`) is correctly re-escaped.
    """
    return "%2F".join(quote(part, safe="/") for part in path.split("%2F"))


_BASE64_MARKER_RE = re.compile(r";base64,", re.IGNORECASE)
_MIME_SUBTYPE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+-]*")
_MIME_PARAM_RE = re.compile(r"[A-Za-z0-9-]+(?:=[^\s;]+)?")
_NON_B64_RE = re.compile(r"[^A-Za-z0-9+/]")

# Official IANA top-level media types seen in inline data URIs.
_VALID_MEDIA_TYPES = frozenset(
    {
        "application",
        "audio",
        "example",
        "font",
        "haptics",
        "image",
        "message",
        "model",
        "multipart",
        "text",
        "video",
    }
)


def _recover_missing_data_url(item_url: str) -> str | None:
    """Recover inline base64 data missing its ``data:`` scheme prefix.

    Detects relative (``image/jpeg;base64,...``), root-relative
    (``/image/png;base64,...``), HTTP-resolved
    (``https://example.com/node/image/jpeg;base64,...``), and malformed
    ``data://...`` values, stripping any fake prefix and stray whitespace in the
    base64 payload. Returns ``None`` when ``item_url`` already has a valid
    ``data:`` scheme or is not a recognizable malformed inline base64 payload.
    """
    prefix_lower = item_url[:7].lower()
    if prefix_lower.startswith("data:") and not prefix_lower.startswith("data://"):
        return None

    marker_match = _BASE64_MARKER_RE.search(item_url)
    if not marker_match:
        return None

    before = item_url[: marker_match.start()]
    payload = item_url[marker_match.end() :]

    if "?" in before or "#" in before:
        return None

    parts = urlsplit(before)
    if parts.scheme == "data" and before[:7].lower() == "data://":
        candidate_path = before[7:].lstrip("/")
    elif parts.scheme == "" and parts.netloc.lower() in _VALID_MEDIA_TYPES:
        candidate_path = parts.netloc + parts.path
    elif parts.scheme in ("", "http", "https"):
        candidate_path = parts.path
    else:
        return None

    prefix, sep, subtype_and_params = candidate_path.rpartition("/")
    if not sep or not subtype_and_params:
        return None
    mime_type = prefix.rpartition("/")[2]
    if not mime_type:
        return None
    mediatype = f"{mime_type}/{subtype_and_params}"

    subtype_essence, has_params, mime_params = subtype_and_params.partition(";")
    if mime_type.lower() not in _VALID_MEDIA_TYPES:
        return None
    if not _MIME_SUBTYPE_RE.fullmatch(subtype_essence):
        return None
    if has_params and (
        not mime_params
        or not all(_MIME_PARAM_RE.fullmatch(param) for param in mime_params.split(";"))
    ):
        return None

    stripped_payload = "".join(payload.split())
    if not stripped_payload:
        return None
    if stripped_payload.endswith("=="):
        core = stripped_payload[:-2]
    elif stripped_payload.endswith("="):
        core = stripped_payload[:-1]
    else:
        core = stripped_payload
    if not core or _NON_B64_RE.search(core):
        return None

    return f"data:{mediatype};base64,{stripped_payload}"


def _remove_dot_segments(path: str) -> str:
    """Remove '.' and '..' segments from a path, per RFC 3986 section 5.2.4

    Unlike a naive implementation based on splitting the path on '/', this keeps
    empty segments (i.e. consecutive slashes), since those are part of the path.

    `path` must always start with a '/' (which the only caller, `_urljoin`,
    guarantees).
    """
    if not path.startswith("/"):
        raise AssertionError("path must start with '/'")

    output: list[str] = []
    while path:
        if path.startswith("/./") or path == "/.":
            path = "/" + path[3:]
        elif path.startswith("/../") or path == "/..":
            path = "/" + path[4:]
            if output:
                output.pop()
        else:
            end = path.find("/", 1)
            segment, path = (path, "") if end == -1 else (path[:end], path[end:])
            output.append(segment)
    return "".join(output)


def _urljoin(base: str, url: str | None) -> str:
    """Join a base URL and a possibly relative URL, like `urllib.parse.urljoin`

    Unlike `urllib.parse.urljoin`, empty path segments (i.e. consecutive slashes)
    are not collapsed while merging a relative-path reference onto the base URL's
    path, matching how browsers resolve such references (RFC 3986 section 5.3).

    `base` must always be a non-empty absolute URL.
    """
    if not base:
        raise AssertionError("base must be a non-empty absolute URL")
    if not url:
        return base

    bscheme, bnetloc, bpath, bquery, _bfragment = urlsplit(base)
    scheme, netloc, path, query, fragment = urlsplit(url, bscheme)

    if scheme != bscheme or scheme not in uses_relative:
        return url

    if netloc:
        return urlunsplit((scheme, netloc, path, query, fragment))
    netloc = bnetloc

    if not path:
        path = bpath
        if not query:
            query = bquery
        return urlunsplit((scheme, netloc, path, query, fragment))

    merged_path = (
        path if path.startswith("/") else bpath.rpartition("/")[0] + "/" + path
    )

    return urlunsplit(
        (scheme, netloc, _remove_dot_segments(merged_path), query, fragment)
    )


class HttpUrl:
    """A utility class representing an HTTP url, usefull to pass this data around

    Includes a basic validation, ensuring that URL is encoded, scheme is provided.
    """

    def __init__(self, value: str) -> None:
        HttpUrl.check_validity(value)
        self._value = value

    def __eq__(self, __value: object) -> bool:
        return isinstance(__value, HttpUrl) and __value.value == self.value

    def __hash__(self) -> int:
        return self.value.__hash__()

    def __str__(self) -> str:
        return f"HttpUrl({self.value})"

    def __repr__(self) -> str:
        return f"HttpUrl({self.value})"  # pragma: no cover

    @property
    def value(self) -> str:
        return self._value

    @classmethod
    def check_validity(cls, value: str) -> None:
        parts = urlsplit(value)

        if parts.scheme.lower() not in ["http", "https"]:
            raise ValueError(
                f"Incorrect HttpUrl scheme in value: {value} {parts.scheme}"
            )

        if not parts.hostname:
            raise ValueError(f"Unsupported empty hostname in value: {value}")

        if parts.hostname.lower() not in value:
            raise ValueError(f"Unsupported upper-case chars in hostname : {value}")


class ZimPath:
    """A utility class representing a ZIM path, usefull to pass this data around

    Includes a basic validation, ensuring that path does start with scheme, hostname,...

    A value produced by `ArticleUrlRewriter.normalize` is prefixed with `REPLAY_MARKER`,
    but a `ZimPath` may also be built directly from an unmarked value (e.g. a static
    asset path not derived from an HTTP URL), so `check_validity` accepts both.
    """

    def __init__(self, value: str) -> None:
        ZimPath.check_validity(value)
        self._value = value

    def __eq__(self, __value: object) -> bool:
        return isinstance(__value, ZimPath) and __value.value == self.value

    def __hash__(self) -> int:
        return self.value.__hash__()

    def __str__(self) -> str:
        return f"ZimPath({self.value})"

    def __repr__(self) -> str:
        return f"ZimPath({self.value})"  # pragma: no cover

    @property
    def value(self) -> str:
        return self._value

    @classmethod
    def check_validity(cls, value: str) -> None:
        parts = urlsplit(value)

        if parts.scheme:
            raise ValueError(f"Unexpected scheme in value: {value} {parts.scheme}")

        if parts.hostname:
            raise ValueError(f"Unexpected hostname in value: {value} {parts.hostname}")

        if parts.username:
            raise ValueError(f"Unexpected username in value: {value} {parts.username}")

        if parts.password:
            raise ValueError(f"Unexpected password in value: {value} {parts.password}")


@dataclass
class RewriteResult:
    absolute_url: str
    rewriten_url: str
    zim_path: ZimPath | None


class ArticleUrlRewriter:
    """
    Rewrite urls in article.

    This is typically used to rewrite urls found in an HTML document, but can be used
    beyong that usage.
    """

    additional_rules: ClassVar[list[AdditionalRule]] = COMPILED_FUZZY_RULES
    additional_unrules: ClassVar[list[AdditionalRule]] = COMPILED_DEFUZZY_RULES

    def __init__(
        self,
        *,
        article_url: HttpUrl,
        article_path: ZimPath | None = None,
        existing_zim_paths: set[ZimPath] | None = None,
        missing_zim_paths: set[ZimPath] | None = None,
    ):
        """
        Initialise the rewriter

        Args:
          article_url: URL where the original document was located, used to resolve
        relative URLS which will be passed
          existing_zim_paths: list of ZIM paths which are known to exist, useful if one
        wants to rewrite the URL to a local one only if item exists in the ZIM
          missing_zim_paths: list of ZIM paths which are known to already be missing
        from the existing_zim_paths ; usefull only in complement with this variable ;
        new missing entries will be added as URLs are normalized in this function
        """
        self.article_path = article_path or ArticleUrlRewriter.normalize(article_url)
        self.article_url = article_url
        self.existing_zim_paths = existing_zim_paths
        self.missing_zim_paths = missing_zim_paths

    def get_item_path(self, item_url: str, base_href: str | None) -> ZimPath:
        """Utility to transform an item URL into a ZimPath"""

        item_absolute_url = _urljoin(
            _urljoin(self.article_url.value, base_href), item_url
        )
        return ArticleUrlRewriter.normalize(HttpUrl(item_absolute_url))

    def __call__(
        self,
        item_url: str,
        base_href: str | None,
        *,
        rewrite_all_url: bool = True,
    ) -> RewriteResult:
        """Rewrite a url contained in a article.

        The url is "fully" rewrited to point to a normalized entry path
        """

        try:
            item_url = item_url.strip()

            if (recovered := _recover_missing_data_url(item_url)) is not None:
                return RewriteResult(
                    absolute_url=recovered,
                    rewriten_url=recovered,
                    zim_path=None,
                )

            item_absolute_url = _urljoin(
                _urljoin(self.article_url.value, base_href), item_url
            )

            # Make case of standalone fragments more straightforward
            if item_url.startswith("#"):
                return RewriteResult(
                    absolute_url=item_absolute_url,
                    rewriten_url=item_url,
                    zim_path=None,
                )

            item_scheme = urlsplit(item_url).scheme
            if item_scheme and item_scheme not in ("http", "https"):
                return RewriteResult(
                    absolute_url=item_absolute_url,
                    rewriten_url=item_url,
                    zim_path=None,
                )

            item_fragment = urlsplit(item_absolute_url).fragment

            item_path = ArticleUrlRewriter.normalize(HttpUrl(item_absolute_url))

            if rewrite_all_url or (
                self.existing_zim_paths and item_path in self.existing_zim_paths
            ):
                return RewriteResult(
                    absolute_url=item_absolute_url,
                    rewriten_url=self.get_document_uri(item_path, item_fragment),
                    zim_path=item_path,
                )
            else:
                if (
                    self.missing_zim_paths is not None
                    and item_path not in self.missing_zim_paths
                ):
                    logger.debug(f"WARNING {item_path} ({item_url}) not in archive.")
                    # maintain a collection of missing Zim Path to not fill the logs
                    # with duplicate messages
                    self.missing_zim_paths.add(item_path)
                # The url doesn't point to a known entry
                return RewriteResult(
                    absolute_url=item_absolute_url,
                    rewriten_url=item_absolute_url,
                    zim_path=item_path,
                )

        except Exception as exc:  # pragma: no cover
            item_scheme = (
                item_scheme  # pyright: ignore[reportPossiblyUnboundVariable]
                if "item_scheme" in locals()
                else "<not_set>"
            )
            item_absolute_url = (
                item_absolute_url  # pyright: ignore[reportPossiblyUnboundVariable]
                if "item_absolute_url" in locals()
                else "<not_set>"
            )
            item_fragment = (
                item_fragment  # pyright: ignore[reportPossiblyUnboundVariable]
                if "item_fragment" in locals()
                else "<not_set>"
            )
            item_path = (
                item_path  # pyright: ignore[reportPossiblyUnboundVariable]
                if "item_path" in locals()
                else "<not_set>"
            )
            logger.debug(
                f"Invalid URL value found in {self.article_url.value}, kept as-is. "
                f"(item_url: {item_url}, "
                f"item_scheme: {item_scheme}, "
                f"item_absolute_url: {item_absolute_url}, "
                f"item_fragment: {item_fragment}, "
                f"item_path: {item_path}, "
                f"rewrite_all_url: {rewrite_all_url}",
                exc_info=exc,
            )
            return RewriteResult(
                absolute_url=item_absolute_url,
                rewriten_url=item_url,
                zim_path=None,
            )

    def get_document_uri(self, item_path: ZimPath, item_fragment: str) -> str:
        """Given an ZIM item path and its fragment, get the URI to use in document

        This function transforms the path of a ZIM item we want to adress from current
        document (HTML / JS / ...) and returns the corresponding URI to use.

        It computes the relative path based on current document location and escape
        everything which needs to be to transform the ZIM path into a valid RFC 3986 URI

        It also append a potential trailing item fragment at the end of the resulting
        URI.

        """
        # REPLAY_MARKER contains no character that makes urlsplit misparse a scheme
        # or hostname out of it (see REPLAY_MARKER's definition), so item_path and
        # article_path can be used as-is: when both are marked, as they normally
        # are, the marker is simply a shared leading segment that cancels out on its
        # own in the relative-path computation below, the same way e.g. a shared
        # hostname segment would.

        # a ZIM path is never URL-encoded, so a `#` in it is a literal character
        # (e.g. coming from a `%23` in original URL) and not a fragment delimiter
        item_parts = urlsplit(item_path.value, allow_fragments=False)

        # item_path is both path + querystring, both will be url-encoded in the document
        # so that readers consider them as a whole and properly pass them to libzim
        item_url = item_parts.path
        if item_parts.query:
            item_url += "?" + item_parts.query
        # drop `.` segments of the article path, as PurePosixPath used to do
        article_path = "/".join(
            part for part in self.article_path.value.split("/") if part != "."
        )
        article_dir = (
            article_path.removesuffix("/")
            if article_path.endswith("/")
            else article_path.rpartition("/")[0]
        )
        relative_path = ArticleUrlRewriter._relative_path(
            item_url.removesuffix("/"), article_dir
        )
        # the last '/' of the path has been removed above, we add it back
        if item_path.value.endswith("/"):
            relative_path += "/"

        return (
            f"{quote(relative_path, safe='/=,')}"
            f"{'#' + item_fragment if item_fragment else ''}"
        )

    @classmethod
    def _relative_path(cls, path: str, start: str) -> str:
        """Relative path from directory `start` to `path`, walking up if needed

        Unlike `PurePosixPath.relative_to`, empty segments are kept, so that
        consecutive slashes in a ZIM path survive in the relative path.
        """
        path_parts = [part for part in path.split("/") if part != "."]
        start_parts = (
            [part for part in start.split("/") if part != "."] if start else []
        )
        common = 0
        for path_part, start_part in zip(path_parts, start_parts, strict=False):
            if path_part != start_part:
                break
            common += 1
        parts = [".."] * (len(start_parts) - common) + path_parts[common:]
        relative_path = "/".join(parts) or "."
        # a leading empty segment would make the link absolute (`/b`) or
        # scheme-relative (`//b`); `./` keeps it relative to the current directory
        if relative_path.startswith("/"):
            relative_path = "./" + relative_path
        return relative_path

    #: A segment which is a run of zero or more `_` followed by exactly one or two
    #: `.`: either an actual dot-segment (no leading `_`) or a previous application
    #: of this same escaping (one or more leading `_`).
    _DOT_SEGMENT_RX: ClassVar[re.Pattern[str]] = re.compile(r"^_*\.{1,2}$")

    @classmethod
    def escape_dot_segments(cls, path: str) -> str:
        """Escape '.' and '..' path segments so they are not resolved as navigation

        Per RFC 3986, a `.` or `..` path segment is a dot-segment which any URI
        consumer removes/resolves while normalizing a reference. A ZIM path must
        keep such a segment as a literal entry name instead, so it is prefixed with
        a `_`, which is not itself special in a ZIM path.

        A segment which is already of this escaped form in the original URL (e.g. a
        literal `_.` or `_..` segment) is escaped the same way, with one more
        leading `_` (e.g. `_.` becomes `__.`, and a further literal `__.` would
        become `___.`), so that it never collides with the escaped form of an
        actual dot-segment.

        Segments which only look like a dot-segment (e.g. `foo..`, `..foo`, `...`)
        are not dot-segments and are left untouched.
        """
        return "/".join(
            f"_{part}" if cls._DOT_SEGMENT_RX.match(part) else part
            for part in path.split("/")
        )

    @classmethod
    def unescape_dot_segments(cls, path: str) -> str:
        """Reverse `escape_dot_segments`: unescape a leading `_` added to a segment

        A segment matching `^_+\\.{1,2}$` (one or more leading `_`, an actual
        dot-segment never appears since `escape_dot_segments` always adds at least
        one `_`) has exactly one leading `_` stripped, e.g. `_.` becomes `.`, and
        `__.` (an escaped, already-once-escaped, literal `_.` segment) becomes `_.`.
        Segments which don't match this shape are left untouched.
        """
        return "/".join(
            part[1:] if re.match(r"^_+\.{1,2}$", part) else part
            for part in path.split("/")
        )

    @classmethod
    def apply_additional_rules(cls, uri: HttpUrl | str) -> str:
        """Apply additional rules on a URL or relative path

        First matching additional rule matching the input value is applied and its
        result is returned.

        If no additional rule is matching, the input is returned as-is.
        """
        value = uri.value if isinstance(uri, HttpUrl) else uri
        for rule in cls.additional_rules:
            if match := rule.match.match(value):
                return match.expand(rule.replace)
        return value

    @classmethod
    def defuzzify(cls, value: str) -> str:
        """Best-effort reverse of `apply_additional_rules`

        First matching `unreplace_pattern` (see `rules/rules.yaml`) is applied and
        its `unreplace` expansion is returned. This is not guaranteed to recover the
        real original value: some fuzzy rules permanently discard information (e.g.
        the real hostname/subdomain or extra query keys), in which case `unreplace`
        only rebuilds a plausible, representative value.

        If no additional unrule is matching, the input is returned as-is.
        """
        for rule in cls.additional_unrules:
            if match := rule.match.match(value):
                return match.expand(rule.replace)
        return value

    @classmethod
    def normalize(cls, url: HttpUrl) -> ZimPath:
        """Transform a HTTP URL into a ZIM path to use as a entry's key.

        According to RFC 3986, a URL allows only a very limited set of characters, so we
        assume by default that the url is encoded to match this specification.

        The transformation rewrites the hostname, the path and the querystring.

        The transformation drops the URL scheme, username, password, port and fragment:
        - we suppose there is no conflict of URL scheme or port: there is no two
        ressources with same hostname, path and querystring but different URL scheme or
          port leading to different content
        - we consider username/password port are purely authentication mechanism which
        have no impact on the content to server
        - we know that the fragment is never passed to the server, it stays in the
        User-Agent, so if we encounter a fragment while normalizing a URL found in a
        document, it won't make its way to the ZIM anyway and will stay client-side

        The transformation consists mainly in decoding the three components so that ZIM
        path is not encoded at all, as required by the ZIM specification.

        Decoding is done differently for the hostname (decoded with puny encoding) and
        the path and querystring (both decoded with url decoding), except for an
        encoded '/' (%2F) in the path which is kept encoded, see `_unquote_path`.

        The final transformation is the application of fuzzy rules (sourced from wabac)
        to transform some URLs into replay URLs and drop some useless stuff.

        Returned value is a ZIM path, without any puny/url encoding applied, ready to be
        passed to python-libzim for UTF-8 encoding, prefixed with `REPLAY_MARKER`.
        """

        url_parts = urlsplit(url.value)

        if not url_parts.hostname:
            # cannot happen because of the HttpUrl checks, but important to please the
            # type checker
            raise Exception("Hostname is missing")  # pragma: no cover

        # decode the hostname if it is punny-encoded
        hostname = (
            idna.decode(url_parts.hostname)
            if url_parts.hostname.startswith("xn--")
            else url_parts.hostname
        )

        path = url_parts.path

        if path:
            # unquote the path so that it is stored unencoded in the ZIM as required by
            # ZIM specification, except for an encoded '/' (%2F) which is kept encoded,
            # see `_unquote_path`
            path = _unquote_path(path)
        else:
            # if path is empty, we need a "/" to remove ambiguities, e.g.
            # https://example.com and https://example.com/ must all lead to the same ZIM
            # entry to match RFC 3986 section 6.2.3:
            # https://www.rfc-editor.org/rfc/rfc3986#section-6.2.3
            path = "/"

        query = url_parts.query

        # if query is missing, we do not add it at all, not even a trailing ? without
        # anything after it
        if url_parts.query:
            # `+`` in query parameter must be decoded as space first to remove
            # ambiguities between a space (encoded as `+` in url query parameter) and a
            # real plus sign (encoded as %2B but soon decoded in ZIM path)
            query = query.replace("+", " ")
            # unquote the query so that it is stored unencoded in the ZIM as required by
            # ZIM specification
            query = "?" + unquote(query)
        else:
            query = ""

        # consecutive slashes are kept as they are: `a//b` and `a/b` are different URLs
        # which may serve different content
        fuzzified_url = ArticleUrlRewriter.apply_additional_rules(
            f"{hostname}{path}{query}"
        )

        return ZimPath(
            REPLAY_MARKER + ArticleUrlRewriter.escape_dot_segments(fuzzified_url)
        )

    @classmethod
    def denormalize(cls, path: ZimPath) -> HttpUrl:
        """Best-effort reverse of `normalize`: reconstruct a plausible original URL

        This is not guaranteed to recover the exact original URL: fuzzy rules are
        lossy by construction (e.g. `defuzzify` can only rebuild a representative
        hostname/subdomain, and some discarded query keys are gone for good), and
        the scheme is always reconstructed as `https` (the scheme is dropped by
        `normalize` and never recoverable). Port is also always dropped (same
        reason).

        Raises ValueError if `path` was never produced by `normalize` (i.e. its
        value does not start with `REPLAY_MARKER`), since such a path has no
        original URL to reconstruct (e.g. a static asset path like
        `_zim_static/wombat.js`).
        """
        if not path.value.startswith(REPLAY_MARKER):
            raise ValueError(f"Cannot denormalize an unmarked ZIM path: {path.value}")

        value = path.value.removeprefix(REPLAY_MARKER)
        value = ArticleUrlRewriter.unescape_dot_segments(value)
        value = ArticleUrlRewriter.defuzzify(value)

        # host is always followed by a '/' starting the path, since `normalize`
        # always ensures the path is non-empty (defaulting to '/')
        host, _, rest = value.partition("/")
        rest = "/" + rest

        # query, if any, starts at the first literal '?' `normalize` inserted;
        # ambiguous only if the path itself legitimately contains a literal '?'
        # (a valid, if rare, ZIM path shape, see module docstring), same best-effort
        # caveat as fuzzy-rule lossiness
        path_part, sep, query_part = rest.partition("?")

        quoted_path = _requote_path(path_part)
        quoted_query = (
            f"?{quote(query_part, safe='=&').replace('%20', '+')}" if sep else ""
        )

        if not host.isascii():
            host = idna.encode(host).decode()

        return HttpUrl(f"https://{host}{quoted_path}{quoted_query}")
