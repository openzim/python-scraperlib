"""URI handling module"""

import urllib.parse

from zimscraperlib.misc import first


def _netloc(
    username: str | None,
    password: str | None,
    hostname: str | None,
    port: str | int | None,
) -> str:
    """Authority string. IPv6 hosts are bracketed, and port 0 is kept."""
    user = username or ""
    secret = password or ""
    if user or secret:
        auth = f"{user}:{secret}@" if secret else f"{user}@"
    else:
        auth = ""

    host = hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"

    if port is None or port == "":
        return f"{auth}{host}"
    return f"{auth}{host}:{port}"


def rebuild_uri(  # noqa: PLR0917
    uri: urllib.parse.ParseResult,
    scheme: str | None = None,
    username: str | None = None,
    password: str | None = None,
    hostname: str | None = None,
    port: str | int | None = None,
    path: str | None = None,
    params: str | None = None,
    query: str | None = None,
    fragment: str | None = None,
) -> urllib.parse.ParseResult:
    """new ParseResult named tuple from uri with requested part updated"""
    username = first(username, uri.username)
    password = first(password, uri.password)
    hostname = first(hostname, uri.hostname)
    port = first(port, uri.port)
    netloc = _netloc(username, password, hostname, port)
    return urllib.parse.urlparse(
        urllib.parse.urlunparse(
            (
                first(scheme, uri.scheme),
                netloc,
                first(path, uri.path),
                first(params, uri.params),
                first(query, uri.query),
                first(fragment, uri.fragment),
            )
        )
    )
