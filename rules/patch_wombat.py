"""Patch the vendored wombat.js with local, interim fixes for issues that
have been reported upstream (webrecorder/wombat) but are not fixed there
yet:

- fetch() converting POST (and other non-GET) requests to GET, the same
  way its XMLHttpRequest override already does (webrecorder/wombat#242).
- Element properties (`img.src`, `script.src`, `link.href`, `a.href` and
  its derived `.pathname`/`.search`/..., `Attr.value`) not returning a
  server-side-rewriter-recorded original the same way `getAttribute`
  already does, and not forgetting that recorded original once the
  property is assigned (webrecorder/wombat#240).
- `extractOriginalURL()` deferring to a new `wb_info.extract_original_url_function`
  hook, the same way `rewriteUrl()` already defers to `wb_info.rewrite_function`,
  so our own `denormalize()`/`defuzzify()` (zimscraperlib.rewriting.url_rewriting,
  javascript/src/wombatSetup.js) get a chance at reconstructing a plausible
  original URL for cases `extractOriginalURL`'s own pywb-oriented heuristic can
  never handle (our rewriting scheme doesn't embed an absolute URL the way pywb's
  does) -- CSS `url()` reads, `document.referrer`, dynamically created elements,
  and (unlike the narrower Location-getter patch this supersedes, previously here
  for openzim/python-scraperlib#382, webrecorder/wombat#244) `location.replace()`/
  `.assign()`/`updateLocation` (openzim/python-scraperlib#396).
- `CSSStyleSheet.prototype.replaceSync`/`.replace()` (the Constructable
  Stylesheets API used by Shadow DOM web components to adopt a stylesheet built
  from a plain JS string, e.g. `new CSSStyleSheet().replaceSync(cssText)`) not
  rewriting `url()` references in that text, unlike `insertRule()` (which already
  calls `rewriteStyle()`) -- so any `url()` in such a sheet stays as the original,
  unrewritten, absolute URL and 404s on replay. Not yet reported upstream.

This script is invoked via `execute_after` on the wombat.js `get_file` action
in openzim.toml, right after wombat.js is downloaded, so it runs on every
build. Each patch below is applied and checked independently, and is
idempotent: a wombat.js that is already patched (e.g. because `get_file`
skipped re-downloading it) is left untouched.
"""

import logging
from pathlib import Path

logging.basicConfig(level=logging.INFO)

wombat_js = (
    Path(__file__)
    .joinpath("../../src/zimscraperlib/rewriting/statics/wombat.js")
    .resolve()
)

wombat_workers_js = (
    Path(__file__)
    .joinpath("../../src/zimscraperlib/rewriting/statics/wombatWorkers.js")
    .resolve()
)

if not wombat_js.exists():
    logging.warning("Skipping wombat.js patching, file is missing")
    raise SystemExit(0)

# --- fetch() override ---------------------------------------------------
#
# Without this, wombat.js's `window.fetch` override only rewrites the
# request URL: it leaves method and body untouched. Any page that calls
# `fetch()` with a POST (rather than XMLHttpRequest) therefore has that
# POST sent, as-is, to a server that only replays GET-converted content
# baked into the ZIM at scrape time, and 404s. This is exactly how
# YouTube's embedded player fetches its InnerTube player-config
# (`/youtubei/v1/player`): the request 404s, the player's JSON.parse() of
# the error page throws, and video playback breaks right after the user
# clicks Play.
#
# A fix for this has been proposed upstream (webrecorder/wombat), but it
# uses wombat's own full postToGetUrl() conversion, which flattens the
# request body into the query string. That does not match how our own
# scrape-time tooling (warc2zim) currently names a POST-converted ZIM
# entry: just `<original-url>&__wb_method=<METHOD>`, with the body dropped
# entirely (this can be verified directly on a built ZIM, e.g. for the
# `youtubei/v1/player`, `youtubei/v1/next` and WAA `GenerateIT` entries).
# So, until that upstream fix ships *and* our own scrape-time POST naming
# is made to match it, this patch intentionally uses the simpler,
# body-dropping convention instead, to stay consistent with how ZIMs are
# actually built today.
#
# Only the plain `fetch(url, {method, body})` call form is patched here:
# that is the one that reaches this code with a still-pristine, unrewritten
# URL. A `fetch(new Request(url, {method, body}))` call is instead handled
# by the Request-constructor patch below; by the time it reaches here, the
# Request object already carries its final, rewritten GET url.
FETCH_ORIGINAL = (
    "if(this.$wbwindow.fetch){var p=this.$wbwindow.fetch;"
    "this.$wbwindow.fetch=function(e,r){var i;"
    "if(e instanceof Request){var o=t.rewriteUrl(e.url);"
    "e.__WB_no_unrewrite=!0,i=o===e.url?e:new Request(o,e),"
    "delete e.__WB_no_unrewrite}"
    "else e=t.rewriteUrl(e.toString()),i=new Request(e,r);"
    "return p.call(t.proxyToObj(this),i)}}"
)

FETCH_PATCHED = (
    "if(this.$wbwindow.fetch){var p=this.$wbwindow.fetch;"
    "this.$wbwindow.fetch=function(e,r){var i;"
    "if(t.wb_info&&t.wb_info.convert_post_to_get&&!(e instanceof Request)){"
    'var curMethod=((r&&r.method)||"GET").toUpperCase();'
    'if("GET"!==curMethod&&"HEAD"!==curMethod){'
    'var curUrl=e.toString(),sep=curUrl.indexOf("?")>-1?"&":"?";'
    'e=curUrl+sep+"__wb_method="+curMethod,'
    'r=Object.assign({},r,{method:"GET",body:undefined})'
    "}}"
    "if(e instanceof Request){var o=t.rewriteUrl(e.url);"
    "e.__WB_no_unrewrite=!0,i=o===e.url?e:new Request(o,e),"
    "delete e.__WB_no_unrewrite}"
    "else e=t.rewriteUrl(e.toString()),i=new Request(e,r);"
    "return p.call(t.proxyToObj(this),i)}}"
)

# --- Request constructor override ---------------------------------------
#
# Handles `new Request(url, {method, body})` (and `fetch(new Request(...))`,
# which goes through this same constructor first). `r` here is the closed-
# over *native* Request class (captured before the override replaces
# `window.Request`), so building via `new r(...)` does not recurse back
# into this override.
REQUEST_ORIGINAL = (
    "this.$wbwindow.Request&&this.$wbwindow.Request.prototype){"
    "var l=this.$wbwindow.Request;this.$wbwindow.Request=(r=this.$wbwindow.Request,"
    'function e(i,o){t.domConstructorErrorChecker(this,"Request",arguments);'
    'var n=o||{},s=i;switch(typeof i){case"string":s=t.rewriteUrl(i);break;'
    'case"object":if(s=i,i.url){var a=t.rewriteUrl(i.url);'
    "a!==i.url&&(s=new r(a,i))}else i.href&&(s=t.rewriteUrl(i.toString(),!0))}"
    "let h=!1;if(n&&n.referrer){var w=t.rewriteUrl(n.referrer);"
    "w!==n.referrer&&(n instanceof e?(n.__WB_no_unrewrite=!0,h=!0):n.referrer=w)}"
    "var c=new r(s,n);return h&&delete n.__WB_no_unrewrite,c}),"
    "this.$wbwindow.Request.prototype=l.prototype,"
    'Object.defineProperty(this.$wbwindow.Request.prototype,"constructor",'
    "{value:this.$wbwindow.Request}),"
    'this.overridePropExtract(this.$wbwindow.Request.prototype,"url"),'
    'this.overridePropExtract(this.$wbwindow.Request.prototype,"referrer")}'
)

REQUEST_PATCHED = (
    "this.$wbwindow.Request&&this.$wbwindow.Request.prototype){"
    "var l=this.$wbwindow.Request;this.$wbwindow.Request=(r=this.$wbwindow.Request,"
    'function e(i,o){t.domConstructorErrorChecker(this,"Request",arguments);'
    "if(t.wb_info&&t.wb_info.convert_post_to_get){"
    'var cm=((o&&o.method)||(i&&typeof i==="object"&&i.method)||"GET").toUpperCase();'
    'if("GET"!==cm&&"HEAD"!==cm){'
    'var cu=typeof i==="string"?i:'
    "(i&&i.url!==undefined?i.url:(i&&i.href!==undefined?i.toString():null));"
    "if(null!==cu){"
    'var csep=cu.indexOf("?")>-1?"&":"?",cnew=cu+csep+"__wb_method="+cm;'
    'if(typeof i==="string"||i.url===undefined){'
    'i=cnew,o=Object.assign({},o,{method:"GET",body:undefined})'
    "}else{"
    'i=new r(cnew,{method:"GET",body:undefined,headers:i.headers,'
    "credentials:i.credentials,mode:i.mode,cache:i.cache,redirect:i.redirect,"
    "referrer:i.referrer,referrerPolicy:i.referrerPolicy,integrity:i.integrity,"
    "keepalive:i.keepalive,signal:i.signal})"
    "}}}}"
    'var n=o||{},s=i;switch(typeof i){case"string":s=t.rewriteUrl(i);break;'
    'case"object":if(s=i,i.url){var a=t.rewriteUrl(i.url);'
    "a!==i.url&&(s=new r(a,i))}else i.href&&(s=t.rewriteUrl(i.toString(),!0))}"
    "let h=!1;if(n&&n.referrer){var w=t.rewriteUrl(n.referrer);"
    "w!==n.referrer&&(n instanceof e?(n.__WB_no_unrewrite=!0,h=!0):n.referrer=w)}"
    "var c=new r(s,n);return h&&delete n.__WB_no_unrewrite,c}),"
    "this.$wbwindow.Request.prototype=l.prototype,"
    'Object.defineProperty(this.$wbwindow.Request.prototype,"constructor",'
    "{value:this.$wbwindow.Request}),"
    'this.overridePropExtract(this.$wbwindow.Request.prototype,"url"),'
    'this.overridePropExtract(this.$wbwindow.Request.prototype,"referrer")}'
)

# --- extractOriginalURL(): defer to a wb_info.extract_original_url_function hook
#
# `extractOriginalURL` tries to recover the real original URL from a value
# wombat.js itself rewrote, but its heuristic only knows how to reverse a
# pywb-style rewrite (an absolute URL embedded after a timestamp-like
# segment) -- it cannot reverse our own urlRewriteFunction, which flattens a
# URL's host+path+query into one ZIM path string instead. This previously
# left several read paths (CSS `url()`, `document.referrer`, dynamically
# created elements, `location.replace()`/`updateLocation`) unable to recover
# anything useful; a narrower patch here used to special-case the `Location`
# *getters* only (webrecorder/wombat#244), which this supersedes.
#
# `e` is computed just above as the length of whatever abs/rel replay prefix
# was stripped off the front of `i` (the value being extracted). The hook is
# only called when `i` genuinely started with one of those two prefixes (the
# same condition `e`'s own ternary just tested) -- the ternary's other two
# branches (`wb_rel_prefix?1:0`) mean "`i` did not match either prefix at
# all", in which case `i.substr(e)` would be a meaningless 0/1-character
# chop of an unrelated value, not one of our ZIM paths.
#
# `wb_abs_prefix`/`wb_rel_prefix` are themselves derived from `wb_info.prefix`
# (our `prefix`, which already carries REPLAY_MARKER, see REPLAY_MARKER's own
# docstring in wombatSetup.js), so by the time `i.substr(e)` is computed, that
# marker has *already* been consumed as part of the stripped prefix -- the
# hook therefore receives a plain escaped ZIM path, with no REPLAY_MARKER of
# its own to check for. Returning `undefined` from the hook (e.g. `i.substr(e)`
# doesn't decode into a well-formed ZIM path after all) falls through to the
# unmodified heuristic below, unlike `rewrite_function`'s unconditional
# override: `extractOriginalURL` legitimately sees many non-ZIM-path inputs.
EXTRACT_ORIGINAL_URL_ORIGINAL = (
    "e=this.startsWith(i,this.wb_abs_prefix)?this.wb_abs_prefix.length:this."
    "wb_rel_prefix&&this.startsWith(i,this.wb_rel_prefix)?this.wb_rel_prefix."
    'length:this.wb_rel_prefix?1:0;var o=i.indexOf("/http",e);'
)

EXTRACT_ORIGINAL_URL_PATCHED = (
    "e=this.startsWith(i,this.wb_abs_prefix)?this.wb_abs_prefix.length:this."
    "wb_rel_prefix&&this.startsWith(i,this.wb_rel_prefix)?this.wb_rel_prefix."
    "length:this.wb_rel_prefix?1:0;if(this.wb_info.extract_original_url_function&&"
    "(this.startsWith(i,this.wb_abs_prefix)||this.wb_rel_prefix&&this.startsWith("
    "i,this.wb_rel_prefix))){"
    "var c=this.wb_info.extract_original_url_function(i.substr(e));"
    'if(c!==undefined)return c}var o=i.indexOf("/http",e);'
)

# --- Element properties: return and forget a recorded original --------
#
# `getAttribute('src'|'href'|...)` already returns a server-side rewriter's
# recorded original (via `__wb_orig_<attr>`, looked up by `retrieveWBOSRC`),
# but the element *properties* that reflect those attributes (`img.src`,
# `script.src`, `link.href`, `a.href`/`.pathname`/`.search`/..., and
# `Attr.value`) did not, and instead always re-derived their value from the
# rewritten attribute via `extractOriginalURL` -- which, same as the
# Location getters above, cannot reverse our own urlRewriteFunction's
# path+query flattening. `retrieveWBOSRCAsURL` is a new helper, resolving a
# recorded original the way the browser resolves these properties (as an
# absolute URL).
#
# The recorded original is a literal snapshot of the attribute as it stood
# in the source HTML, so it must be resolved against that source document's
# *true* URL (`wb_info.url`) -- not `ownerDocument`'s replay-time one, which
# can diverge from it, e.g. a page served under a fuzzy-rule-normalized
# path (openzim/python-scraperlib#398). Passing a `{baseURI: wb_info.url}`
# stand-in into wombat's own `resolveRelUrl` reuses its existing fallback chain
# (current/top document baseURI) for the rare case `wb_info.url` isn't set.
#
# Each property's setter is also patched to forget the recorded original
# (via `removeWBOSRC`) when the property is assigned, same as `setAttribute`
# already does -- otherwise e.g. `img.src = x` would leave the old recorded
# value behind and `getAttribute('src')`/`img.src` would keep returning it.
RETRIEVE_WBOSRC_ORIGINAL = (
    'b.prototype.retrieveWBOSRC=function(t,e="src"){var r;if("SCRIPT"==='
    't.tagName&&"src"===e&&!t.__$removedWBOSRC$__)return null==(r=this.'
    'wb_getAttribute?this.wb_getAttribute.call(t,"__wb_orig_src"):t.'
    'getAttribute("__wb_orig_src"))&&(t.__$removedWBOSRC$__=!0),r;if(e){'
    "var i=this.wbOrigAttrName(e),o=this.wb_getAttribute?this."
    "wb_getAttribute.call(t,i):t.getAttribute(i);return null==o?void 0:o}}"
)

RETRIEVE_WBOSRC_PATCHED = (
    'b.prototype.retrieveWBOSRC=function(t,e="src"){if(!t||1!==t.nodeType)'
    'return;var r;if("SCRIPT"===t.tagName&&"src"===e&&!t.'
    "__$removedWBOSRC$__)return null==(r=this.wb_getAttribute?this."
    'wb_getAttribute.call(t,"__wb_orig_src"):t.getAttribute('
    '"__wb_orig_src"))&&(t.__$removedWBOSRC$__=!0),r;if(e){'
    "var i=this.wbOrigAttrName(e),o=this.wb_getAttribute?this."
    "wb_getAttribute.call(t,i):t.getAttribute(i);return null==o?void 0:o}},"
    "b.prototype.retrieveWBOSRCAsURL=function(t,e){if(!t||1!==t.nodeType||"
    "!t.hasAttribute(e))return;var r=this.retrieveWBOSRC(t,e);if(!r)"
    "return;try{return this.resolveRelUrl(r,{baseURI:this.wb_info&&"
    "this.wb_info.url})}catch(i){"
    "return}}"
)

REMOVE_WBOSRC_ORIGINAL = (
    'b.prototype.removeWBOSRC=function(t,e="src"){if("SCRIPT"===t.tagName'
    '&&"src"===e&&!t.__$removedWBOSRC$__)return t.hasAttribute('
    '"__wb_orig_src")&&t.removeAttribute("__wb_orig_src"),void(t.'
    "__$removedWBOSRC$__=!0);if(e){var r=this.wbOrigAttrName(e);t."
    "hasAttribute(r)&&t.removeAttribute(r)}}"
)

REMOVE_WBOSRC_PATCHED = (
    'b.prototype.removeWBOSRC=function(t,e="src"){if(!t||1!==t.nodeType)'
    'return;if("SCRIPT"===t.tagName&&"src"===e&&!t.__$removedWBOSRC$__)'
    'return t.hasAttribute("__wb_orig_src")&&t.removeAttribute('
    '"__wb_orig_src"),void(t.__$removedWBOSRC$__=!0);if(e){var r=this.'
    "wbOrigAttrName(e);t.hasAttribute(r)&&t.removeAttribute(r)}}"
)

ATTR_VALUE_ORIGINAL = (
    "b.prototype.newAttrObjGetSet=function(t,e){var r=this,i=this."
    "getOrigGetter(t,e),o=this.getOrigSetter(t,e);this.defProp(t,e,"
    "(function(t){var e=r.proxyToObj(this),i=t;return r.isAttrObjRewrite(e)"
    "&&(i=r.performAttributeRewrite(e.ownerElement,e.name,t,e.ownerDocument"
    ",!1)),o.call(e,i)}),(function(){var t=r.proxyToObj(this),e=i.call(t);"
    "return r.isAttrObjRewrite(t)?r.extractOriginalURL(e):e}))}"
)

ATTR_VALUE_PATCHED = (
    "b.prototype.newAttrObjGetSet=function(t,e){var r=this,i=this."
    "getOrigGetter(t,e),o=this.getOrigSetter(t,e);this.defProp(t,e,"
    "(function(t){var e=r.proxyToObj(this),i=t;return r.isAttrObjRewrite(e)"
    "&&(r.removeWBOSRC(e.ownerElement,e.name),i=r.performAttributeRewrite("
    "e.ownerElement,e.name,t,e.ownerDocument,!1)),o.call(e,i)}),"
    "(function(){var t=r.proxyToObj(this),e=i.call(t);if(r.isAttrObjRewrite"
    "(t)){var a=r.retrieveWBOSRC(t.ownerElement,t.name);return a||r."
    "extractOriginalURL(e)}return e}))}"
)

OVERRIDE_ATTR_ORIGINAL = (
    "b.prototype.overrideAttr=function(t,e,r){var i=this.getOrigGetter(t,e"
    "),o=this.getOrigSetter(t,e),n=this;this.defProp(t,e,(function(t){"
    '"js_"===r&&(this.__$removedWBOSRC$__||n.removeWBOSRC(this));var i=n.'
    'rewriteUrl(t,!1,"module"===this.type?"esm_":r);return o?o.call(this,'
    "i):n.wb_setAttribute?n.wb_setAttribute.call(this,e,i):void 0}),"
    "(function(){var t;return i?t=i.call(this):n.wb_getAttribute&&(t=n."
    "wb_getAttribute.call(this,e)),t=n.extractOriginalURL(t),this."
    '__WB_blank&&"about:blank"===t?"":t}))}'
)

OVERRIDE_ATTR_PATCHED = (
    "b.prototype.overrideAttr=function(t,e,r){var i=this.getOrigGetter(t,e"
    "),o=this.getOrigSetter(t,e),n=this;this.defProp(t,e,(function(t){n."
    'removeWBOSRC(this,e);var i=n.rewriteUrl(t,!1,"module"===this.type?'
    '"esm_":r);return o?o.call(this,i):n.wb_setAttribute?n.wb_setAttribute'
    ".call(this,e,i):void 0}),(function(){"
    'if("content"!==e){var w=n.retrieveWBOSRCAsURL(this,e);if(w)return w}'
    "var t;return i?t=i.call(this):n.wb_getAttribute&&(t=n.wb_getAttribute"
    ".call(this,e)),t=n.extractOriginalURL(t),this.__WB_blank&&"
    '"about:blank"===t?"":t}))}'
)

ANCHOR_AREA_ORIGINAL = (
    "b.prototype.overrideAnchorAreaElem=function(t){if(t&&t.prototype){for"
    '(var e={},r=t.prototype,i=function(t,r){var i=e["set_"+t];return i?'
    'i.call(this,r):""},o=function(t){var r=e["get_"+t];return r?r.call('
    'this):""},n=0;n<this.URL_PROPS.length;n++){var s=this.URL_PROPS[n];e['
    '"get_"+s]=this.getOrigGetter(r,s),e["set_"+s]=this.getOrigSetter(r,s)'
    ",Object.defineProperty&&this.defProp(r,s,this.makeSetLocProp(s,i,o),"
    "this.makeGetLocProp(s,o),!0)}r.toString=function(){return this.href}"
    "}}"
)

ANCHOR_AREA_PATCHED = (
    "b.prototype.overrideAnchorAreaElem=function(t){if(t&&t.prototype){for"
    "(var e={},r=t.prototype,l=this,i=function(t,r){l.removeWBOSRC(this,"
    '"href");var i=e["set_"+t];return i?i.call(this,r):""},o=function(t){'
    'if("href"===t&&!this._no_rewrite){var c=l.retrieveWBOSRCAsURL(this,'
    '"href");if(c)return l.rewriteUrl(c)}var r=e["get_"+t];return r?r.call'
    '(this):""},n=0;n<this.URL_PROPS.length;n++){var s=this.URL_PROPS[n];e'
    '["get_"+s]=this.getOrigGetter(r,s),e["set_"+s]=this.getOrigSetter(r,s'
    "),Object.defineProperty&&this.defProp(r,s,this.makeSetLocProp(s,i,o),"
    "this.makeGetLocProp(s,o),!0)}r.toString=function(){return this.href}"
    "}}"
)

OVERRIDE_HREF_ORIGINAL = (
    "b.prototype.overrideHrefAttr=function(t,e){var r=this.getOrigGetter("
    't,"href"),i=this.getOrigSetter(t,"href"),o=this;this.defProp(t,"href'
    '",(function(t){var r;return"string"!=typeof t&&(t=String(t)),r="cs_"'
    '===e&&0===t.indexOf("data:text/css")?o.rewriteInlineStyle(t):"LINK'
    '"===this.tagName?o.rewriteUrl(t,!1,o.rwModForElement(this,"href")):o.'
    "rewriteUrl(t,!1,e,this.ownerDocument),i?i.call(this,r):o."
    'wb_setAttribute?o.wb_setAttribute.call(this,"href",r):void 0}),'
    "(function(){var t;return r?t=r.call(this):o.wb_getAttribute&&(t=o."
    'wb_getAttribute.call(this,"href")),this._no_rewrite?t:o.'
    "extractOriginalURL(t)}))}"
)

OVERRIDE_HREF_PATCHED = (
    "b.prototype.overrideHrefAttr=function(t,e){var r=this.getOrigGetter("
    't,"href"),i=this.getOrigSetter(t,"href"),o=this;this.defProp(t,"href'
    '",(function(t){var r;return"string"!=typeof t&&(t=String(t)),o.'
    'removeWBOSRC(this,"href"),r="cs_"===e&&0===t.indexOf("data:text/css")'
    '?o.rewriteInlineStyle(t):"LINK"===this.tagName?o.rewriteUrl(t,!1,o.'
    'rwModForElement(this,"href")):o.rewriteUrl(t,!1,e,this.ownerDocument'
    "),i?i.call(this,r):o.wb_setAttribute?o.wb_setAttribute.call(this,"
    '"href",r):void 0}),(function(){if(!this._no_rewrite){var c=o.'
    'retrieveWBOSRCAsURL(this,"href");if(c)return c}var t;return r?t=r.'
    'call(this):o.wb_getAttribute&&(t=o.wb_getAttribute.call(this,"href"'
    ")),this._no_rewrite?t:o.extractOriginalURL(t)}))}"
)

# --- CSSStyleSheet.prototype.replaceSync()/.replace(): rewrite url() too ----
#
# `insertRule()` already runs its argument through `rewriteStyle()` (the same
# regex-based `url()`/`@import` rewriter used for inline `style` attributes),
# but the Constructable Stylesheets API -- `new CSSStyleSheet()` followed by
# `.replaceSync(cssText)` or the async `.replace(cssText)` -- is not patched
# at all, even though it is the standard way a Shadow DOM web component
# adopts a shared stylesheet built from a plain JS string
# (`shadowRoot.adoptedStyleSheets = [sheet]`). Any `url()` reference in that
# text is never seen by any part of the rewriting pipeline: it is not a
# `text/css` HTTP response (`CssRewriter`), not an inline `<style>` tag or
# `style=""` attribute in captured HTML (`HtmlRewriter`'s inline-CSS path),
# and `JsRewriter` deliberately does not rewrite arbitrary string literals.
# It stays the original, unrewritten, absolute URL, and 404s on replay.
#
# Guarded on each method's own existence (`replaceSync`/`replace`), since
# Constructable Stylesheets is a newer API some engines may not implement.
CSS_STYLESHEET_ORIGINAL = (
    "this.overrideStyleSetProp(t),this.$wbwindow.CSSStyleSheet&&this."
    "$wbwindow.CSSStyleSheet.prototype){var o=this,n=this.$wbwindow."
    "CSSStyleSheet.prototype.insertRule;this.$wbwindow.CSSStyleSheet."
    "prototype.insertRule=function(t,e){return n.call(this,o.rewriteStyle"
    "(t),e)}}this.$wbwindow.CSSRule&&this.$wbwindow.CSSRule.prototype&&"
    'this.overrideStyleAttr(this.$wbwindow.CSSRule.prototype,"cssText")'
)

CSS_STYLESHEET_PATCHED = (
    "this.overrideStyleSetProp(t),this.$wbwindow.CSSStyleSheet&&this."
    "$wbwindow.CSSStyleSheet.prototype){var o=this,n=this.$wbwindow."
    "CSSStyleSheet.prototype.insertRule;this.$wbwindow.CSSStyleSheet."
    "prototype.insertRule=function(t,e){return n.call(this,o.rewriteStyle"
    "(t),e)};if(this.$wbwindow.CSSStyleSheet.prototype.replaceSync){var rs="
    "this.$wbwindow.CSSStyleSheet.prototype.replaceSync;this.$wbwindow."
    "CSSStyleSheet.prototype.replaceSync=function(t){return rs.call(this,"
    "o.rewriteStyle(t))}}if(this.$wbwindow.CSSStyleSheet.prototype.replace)"
    "{var rp=this.$wbwindow.CSSStyleSheet.prototype.replace;this.$wbwindow."
    "CSSStyleSheet.prototype.replace=function(t){return rp.call(this,o."
    "rewriteStyle(t))}}}this.$wbwindow.CSSRule&&this.$wbwindow.CSSRule."
    "prototype&&this.overrideStyleAttr(this.$wbwindow.CSSRule.prototype,"
    '"cssText")'
)

content = wombat_js.read_text(encoding="utf-8")

# --- wombatWorkers.js: honour an info.rewrite_function hook ------------
#
# `Wombat.prototype.rewriteUrl` already defers to `wb_info.rewrite_function`
# in the page context, which is the only way a ZIM path can be produced: our
# paths come from normalisation plus fuzzy rules, not from prefixing an
# original URL, so no value of `prefix`/`prefixMod` could ever yield one.
# `WBWombat` (wombatWorkers.js), wombat's worker-scope counterpart, has no
# such hook and rewrites by prefix concatenation only -- so without this a
# ZIM cannot use it at all, and a web worker gets no URL rewriting for
# fetch/importScripts/Request/the Cache API.
#
# Proposed upstream as webrecorder/wombat#253, mirroring the page-side name
# and precedence; this patch goes away once that ships.
WORKER_REWRITE_URL_ORIGINAL = (
    "e.prototype.rewriteURL=function(e){"
    "var t=this.ensureURL(e,this.info.originalURL);"
    "return t?this.prefixMod?this.prefixMod+t:t:e}"
)

WORKER_REWRITE_URL_PATCHED = (
    "e.prototype.rewriteURL=function(e){"
    "if(this.info.rewrite_function)return this.info.rewrite_function(e);"
    "var t=this.ensureURL(e,this.info.originalURL);"
    "return t?this.prefixMod?this.prefixMod+t:t:e}"
)

# --- wombat.js: set a blob worker up the way a stored one is ----------
#
# `rewriteWorker` reads the code of a `blob:`/`javascript:` worker back and
# prepends its own bootstrap to it, because a blob worker's code never went
# through any server-side rewriting. That bootstrap loads wombatWorkers.js and
# constructs `WBWombat` with a `prefix`/`prefixMod` pair, which is all a pywb
# replay needs -- but not a ZIM, whose paths are not built by prefixing (see
# the wombatWorkers.js patch below). So a blob worker came up with no usable
# rewriting at all, and asked for original URLs that are not in the ZIM.
#
# The replacement hands the same `getWombatInfo()` the page and a stored worker
# get to `initWombatWorker()`, which is also where `rewrite_function` comes
# from. `prefix` and `current_url` are passed in rather than left to the worker
# to derive: a blob worker's own location is an opaque `blob:` URL, which says
# nothing about where the ZIM is served from.
#
# It also sets `__wb_worker_setup_done`, the flag the JS rewriter's own
# bootstrap checks. A blob worker whose code is the text of a stored script --
# what a bundler inlining its worker chunk produces -- carries that bootstrap,
# whose `importScripts()` paths are relative to the stored script's ZIM path
# and cannot resolve against a `blob:` base URL.
#
# This assumes zimscraperlib's own `wb_info`, where `static_prefix` is always
# set (see getWombatInfo in javascript/src/wombatSetup.js).
REWRITE_WORKER_ORIGINAL = (
    "if(this.wb_info.static_prefix||this.wb_info.ww_rw_script)"
    "{var h=this.$wbwindow.document.baseURI;"
    's="(function() { self.importScripts(\'"+'
    '(this.wb_info.ww_rw_script||this.wb_info.static_prefix+"wombatWorkers.js")'
    "+\"'); new WBWombat({'prefix': '\"+this.wb_abs_prefix+"
    "\"', 'prefixMod': '\"+this.wb_abs_prefix+\"wkrf_/', 'originalURL': \""
    '+JSON.stringify(h)+"}); })();"+s}'
)

REWRITE_WORKER_PATCHED = (
    "if(this.wb_info.static_prefix||this.wb_info.ww_rw_script)"
    "{var h=this.$wbwindow.document.baseURI;"
    's="(function() { self.__wb_worker_setup_done = true; self.importScripts("'
    "+JSON.stringify("
    'this.wb_info.ww_rw_script||this.wb_info.static_prefix+"wombatWorkers.js")'
    '+", "+JSON.stringify(this.wb_info.static_prefix+"wombatSetup.js")'
    '+"); if (self.wombatSetup && self.wombatSetup.initWombatWorker) '
    '{ self.wombatSetup.initWombatWorker("+JSON.stringify({'
    "current_url:h,"
    "orig_host:this.wb_info.wombat_host,"
    "orig_scheme:this.wb_info.wombat_scheme,"
    "orig_url:this.wb_info.url||h,"
    "prefix:this.wb_abs_prefix"
    '})+"); } })();"+s}'
)

worker_patches = [
    (
        "Worker-scope rewrite_function hook",
        WORKER_REWRITE_URL_ORIGINAL,
        WORKER_REWRITE_URL_PATCHED,
    ),
]

patches = [
    (
        "Blob worker wombat setup",
        REWRITE_WORKER_ORIGINAL,
        REWRITE_WORKER_PATCHED,
    ),
    ("fetch()/Request() POST-to-GET conversion", FETCH_ORIGINAL, FETCH_PATCHED),
    ("fetch()/Request() POST-to-GET conversion", REQUEST_ORIGINAL, REQUEST_PATCHED),
    (
        "extractOriginalURL() deferring to extract_original_url_function",
        EXTRACT_ORIGINAL_URL_ORIGINAL,
        EXTRACT_ORIGINAL_URL_PATCHED,
    ),
    (
        "CSSStyleSheet.prototype.replaceSync()/.replace() url() rewriting",
        CSS_STYLESHEET_ORIGINAL,
        CSS_STYLESHEET_PATCHED,
    ),
    (
        "Element properties returning/forgetting a recorded original",
        RETRIEVE_WBOSRC_ORIGINAL,
        RETRIEVE_WBOSRC_PATCHED,
    ),
    (
        "Element properties returning/forgetting a recorded original",
        REMOVE_WBOSRC_ORIGINAL,
        REMOVE_WBOSRC_PATCHED,
    ),
    (
        "Element properties returning/forgetting a recorded original",
        ATTR_VALUE_ORIGINAL,
        ATTR_VALUE_PATCHED,
    ),
    (
        "Element properties returning/forgetting a recorded original",
        OVERRIDE_ATTR_ORIGINAL,
        OVERRIDE_ATTR_PATCHED,
    ),
    (
        "Element properties returning/forgetting a recorded original",
        ANCHOR_AREA_ORIGINAL,
        ANCHOR_AREA_PATCHED,
    ),
    (
        "Element properties returning/forgetting a recorded original",
        OVERRIDE_HREF_ORIGINAL,
        OVERRIDE_HREF_PATCHED,
    ),
]


def apply_patches(target: Path, text: str, to_apply: list[tuple[str, str, str]]) -> str:
    """Apply each patch to `text`, idempotently, or fail loudly."""
    for name, original, patched in to_apply:
        if patched in text:
            logging.info("%s: already patched, skipping", name)
        elif original in text:
            text = text.replace(original, patched)
            logging.info("%s: patched successfully", name)
        else:
            raise SystemExit(
                f"{name}: {target.name} does not match the expected (patched "
                "or unpatched) code -- the vendored version likely changed, "
                "this patch needs to be re-derived against the new source"
            )
    return text


wombat_js.write_text(apply_patches(wombat_js, content, patches), encoding="utf-8")

if wombat_workers_js.exists():
    wombat_workers_js.write_text(
        apply_patches(
            wombat_workers_js,
            wombat_workers_js.read_text(encoding="utf-8"),
            worker_patches,
        ),
        encoding="utf-8",
    )
else:
    logging.warning("Skipping wombatWorkers.js patching, file is missing")
