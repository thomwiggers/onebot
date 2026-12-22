"""
test_onebot_urlinfo
----------------------------------

Tests for urlinfo module.
"""

import logging
import os
import os.path
import socket
import unittest
from functools import partial
from pathlib import Path
from typing import ClassVar
from unittest.mock import MagicMock, patch

import requests
from betamax import Betamax

from onebot.plugins.urlinfo import _find_urls
from onebot.testing import BotTestCase

from .test_plugin_users import MockDb

with Betamax.configure() as config:
    config.cassette_library_dir = "tests/fixtures/cassettes"


PUBLIC_ADDRESS = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]


def patch_dns():
    """Resolve all hosts to a public address, so tests don't need a network"""
    return patch(
        "onebot.plugins.urlinfo.socket.getaddrinfo", return_value=PUBLIC_ADDRESS
    )


def patch_page_fetch(session):
    """Fetch pages through this session instead of curl, so it can mock them"""

    def get(_curl_session, *args, **kwargs):
        response = session.get(*args, **kwargs)
        if isinstance(response, requests.Response):
            # Unlike curl, requests defaults to chunks of a single byte, which is
            # slow enough to run into the time limit for reading a page
            response.iter_content = partial(response.iter_content, 65536)
        return response

    return patch("onebot.plugins.urlinfo.curl_requests.Session.get", get)


def mock_requests_get(*args, **kwargs):
    """Mock a response object"""

    class MockResponse:
        """Mocked response object"""

        status_code = 200

        def __init__(self, *args, **kwargs):
            self.ok = True
            self._file_name = Path(os.path.dirname(__file__)).joinpath(
                "fixtures/fb-example.html"
            )
            self._file_size = self._file_name.stat().st_size
            self.headers = {
                "Content-Type": "text/html",
                "Content-Length": f"{self._file_size}",
            }
            self.content = self._file_name.read_bytes()
            self._filehandle = self._file_name.open()

        def iter_content(self):
            yield self.content

        def close(self, *args, **kwargs):
            self._filehandle.close()

    return MockResponse()


class UrlInfoTestCase(BotTestCase):
    """Test the URLInfo module"""

    config: ClassVar[dict] = {
        "includes": ["onebot.plugins.urlinfo", "irc3.plugins.command"],
        "cmd": "!",
        "onebot.plugins.urlinfo": {"twitter_bearer_token": "foo"},
    }

    def setUp(self):
        """Set up the test class"""
        super().setUp()
        self.callFTU()
        self.bot.db = MockDb({"the@boss": {"permissions": {"all_permissions"}}})
        self.bot.log = logging.getLogger("test")
        self.bot.log.setLevel(logging.DEBUG)
        self.plugin = self.bot.get_plugin("onebot.plugins.urlinfo.UrlInfo")

    def test_skip_localhost(self):
        """Assert localhosts are skipped"""

        def crash(slf, *args, **kwargs):
            self.fail("Shouldn't reach process_url_default")

        self.plugin._process_url_default = crash
        self.assertFalse(self.plugin._process_url(None, "http://localhost"))
        self.assertFalse(self.plugin._process_url(None, "http://localhost/test"))
        self.assertFalse(self.plugin._process_url(None, "http://localhost.local"))
        self.assertFalse(self.plugin._process_url(None, "http://localhost.localdomain"))
        self.assertFalse(self.plugin._process_url(None, "http://[::1]/"))
        self.assertFalse(self.plugin._process_url(None, "http://10.0.0.1/"))

    def test_url_finder(self):
        for message, expected in [
            ("https://nos.nl", ["https://nos.nl"]),
            ("Ga naar https://nos.nl.", ["https://nos.nl"]),
            ("Ga naar https://nos.nl,", ["https://nos.nl"]),
            (
                "Ga naar https://nos.nl, https://nos.nl",
                ["https://nos.nl", "https://nos.nl"],
            ),
            ("https://nos.nl/test)", ["https://nos.nl/test"]),
            ("http://nos.nl:80/test)", ["http://nos.nl:80/test"]),
            ("http://nos.nl:80/(test)", ["http://nos.nl:80/(test)"]),
            ("(http://nos.nl/(test))", ["http://nos.nl/(test)"]),
            ("http://nos.nl/(test)test)", ["http://nos.nl/(test)test"]),
            ("<http://nos.nl/test>", ["http://nos.nl/test"]),
        ]:
            self.assertEqual(expected, _find_urls(message), f"String: {message}")

    def test_og_title_preferred_over_title_tag(self):
        """og:title is used instead of <title> when present."""
        session = MagicMock()
        session.get.side_effect = mock_requests_get
        # fb-example.html has og:title "Trolley problem memes" and a very long <title>
        with patch_dns(), patch_page_fetch(session):
            result = self.plugin._process_url(session, "https://facebook.com")
        self.assertIsNotNone(result)
        title = " ".join(result)
        self.assertIn("Trolley problem memes", title)
        self.assertLess(len(title), 320, "og:title should be short")

    def test_too_long_title_truncated(self):
        """Titles longer than 320 characters are truncated."""
        long_title = "A" * 400
        html = f"<html><head><title>{long_title}</title></head><body></body></html>"
        result = self.plugin._extract_title_from_content(html)
        self.assertIsNotNone(result)
        self.assertLess(len(" ".join(result)), 320)

    @patch_dns()
    def test_twitter(self, _dns):
        with requests.Session() as session:
            for url in [
                "https://twitter.com/jack/status/20",
                "https://mobile.twitter.com/jack/status/20",
                "https://twitter.com/Hyves",
                "https://twitter.com/realdonaldtrump/",
                "https://twitter.com/thomwigggers",
                "https://twitter.com/Twitter/status/1278763679421431809",
                "https://twitter.com/Twitter/status/1274087694105075714",
                "https://twitter.com/Twitter/status/13",
                "https://twitter.com/i/web/status/1440605916642959371",
                "https://x.com/",
            ]:
                with (
                    self.subTest(url=url),
                    Betamax(session).use_cassette("twitter", record="none"),
                ):
                    result = self.plugin._process_url(session, url)
                    self.assertIsNone(result)

    @patch_dns()
    def test_url_nos(self, _dns) -> None:
        with (
            requests.Session() as session,
            Betamax(session).use_cassette("test_url_nos", record="none"),
            patch_page_fetch(session),
        ):
            for url, expected_title in [
                (
                    "https://nos.nl/l/2512497",
                    "“Renovatie Binnenhof-complex opnieuw duurder, extra kosten 'aanzienlijk'”",
                ),
            ]:
                with self.subTest(url=url):
                    result = self.plugin._process_url(session, url)
                    self.assertIsNotNone(result)
                    title = " ".join(result)
                    self.assertEqual(title, expected_title)

    @patch_dns()
    def test_instagram(self, _dns):
        """Instagram reel URLs show og:title instead of the generic page title."""
        with requests.Session() as session:
            session.headers.update(
                {
                    "User-Agent": "script:onebot:irc",
                    "Accept-Language": "en-GB, en-US, en, nl-NL, nl",
                    # Betamax bug: it cannot round-trip zstd-compressed bodies
                    # through its JSON cassette format (binary frames get
                    # corrupted), so force gzip to avoid that code path.
                    "Accept-Encoding": "gzip, deflate",
                }
            )
            with (
                Betamax(session).use_cassette("test_instagram", record="none"),
                patch_page_fetch(session),
            ):
                result = self.plugin._process_url(
                    session,
                    "https://www.instagram.com/reel/DXEal3zjIPx/?utm_source=ig_web_copy_link",
                )
                self.assertIsNotNone(result)
                title = " ".join(result)
                self.assertIn("Pannenkoekenboot", title)
                self.assertNotIn("\n", title)
                self.assertIn("Instagram", title)
                self.assertGreater(len(title), len("\u201cInstagram\u201d"))

    @unittest.skipIf("praw_client_id" not in os.environ, "No credentials provided")
    def test_reddit(self):
        with requests.Session() as session:
            for url, expected in [
                ("https://reddit.com/u/DutchDudeWCD", "/u/DutchDudeWCD on Reddit"),
                (
                    "https://www.reddit.com/r/crypto/comments/7jrba2/crypto_is_not_cryptocurrency/",
                    "/r/crypto: “Crypto is not cryptocurrency” by /u/davidw_-",
                ),
                (
                    "https://www.reddit.com/r/crypto/comments/5vqe47/announcing_the_first_sha1_collision/de3ywos/?context=3",
                    "/r/crypto comment by Natanael_L on “Announcing the first SHA1 collision”",
                ),
                (
                    "https://www.reddit.com/media?url=https%3A%2F%2Fi.redd.it%2Fb0fg70hndd4d1.png",
                    "",
                ),
            ]:
                with self.subTest(url=url):
                    result = self.plugin._process_url(session, url)
                    result = " ".join(result)
                    self.assertEqual(result, expected)
