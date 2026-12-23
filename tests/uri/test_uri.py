import urllib.parse
from typing import Any

import pytest

from zimscraperlib.uri import rebuild_uri


@pytest.mark.parametrize(
    "uri,changes,expected",
    [
        ("http://localhost", {}, "http://localhost"),
        ("http://localhost", {"scheme": "tel"}, "tel://localhost"),
        ("http://localhost", {"username": "user"}, "http://user@localhost"),
        ("http://localhost", {"password": "pass"}, "http://:pass@localhost"),
        ("http://localhost", {"hostname": "google.com"}, "http://google.com"),
        ("http://localhost", {"port": "8080"}, "http://localhost:8080"),
        ("http://localhost", {"path": "/welcome"}, "http://localhost/welcome"),
        ("http://localhost", {"params": "me"}, "http://localhost/;me"),
        ("http://localhost", {"query": "token=32"}, "http://localhost?token=32"),
        ("http://localhost", {"fragment": "top"}, "http://localhost#top"),
        (
            "http://localhost",
            {
                "scheme": "https",
                "username": "user",
                "password": "pass",
                "hostname": "google.com",
                "port": "8080",
                "path": "settings",
                "params": "mine",
                "query": "lang=fr&hl=true",
                "fragment": "top",
            },
            "https://user:pass@google.com:8080/settings;mine?lang=fr&hl=true#top",
        ),
        (
            "https://user:pass@google.com:8080/settings;mine?lang=fr&hl=true#top",
            {
                "scheme": "http",
                "username": "",
                "password": "",
                "hostname": "localhost",
                "port": "",
                "path": "",
                "params": "",
                "query": "",
                "fragment": "",
            },
            "http://localhost",
        ),
        ("http://[::1]:8080/a", {}, "http://[::1]:8080/a"),
        ("http://[::1]:8080/a", {"path": "/b"}, "http://[::1]:8080/b"),
        (
            "http://user:pass@[::1]/a",
            {"query": "q=1"},
            "http://user:pass@[::1]/a?q=1",
        ),
        ("http://localhost", {"port": 0}, "http://localhost:0"),
    ],
)
def test_rebuild_uri(uri: str, changes: dict[str, Any], expected: str):
    assert rebuild_uri(urllib.parse.urlparse(uri), **changes).geturl() == expected
