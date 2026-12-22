"""
test_plugin_urlinfo_processors
------------------------------

Tests for how urlinfo handles messages, responses and specific sites
"""

import asyncio
import datetime
import socket
import threading
import unittest
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import MagicMock, patch

import praw
import prawcore
import requests
from curl_cffi import CurlOpt
from curl_cffi.requests import exceptions as curl_exceptions

from onebot.plugins.urlinfo import (
    UrlSkipException,
    _pin_addresses,
    _public_addresses,
    _read_body,
    sizeof_fmt,
    timedelta_format,
)
from onebot.testing import BotTestCase

from .test_plugin_urlinfo import patch_page_fetch
from .test_plugin_users import MockDb

PUBLIC_ADDRESS = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]


def make_response(body=b"", status_code=200, reason="OK", url=None, **headers):
    response = requests.Response()
    response.status_code = status_code
    response.reason = reason
    response.headers.update({k.replace("_", "-"): v for k, v in headers.items()})
    response._content = body
    response._content_consumed = True
    if url is not None:
        response.headers["Location"] = url
    return response


def make_page(title):
    return make_response(f"<title>{title}</title>".encode(), Content_Type="text/html")


class FormattersTestCase(unittest.TestCase):
    def test_sizeof_fmt(self):
        for size, expected in [
            (-1, "large"),
            (1, "1.0B"),
            (1536, "1.5KiB"),
            (3 * 1024**2, "3.0MiB"),
            (1024**8, "1.0YiB"),
        ]:
            with self.subTest(size=size):
                self.assertEqual(sizeof_fmt(size), expected)

    def test_timedelta_format(self):
        for seconds, expected in [
            (5, "0m5s"),
            (3661, "1h1m1s"),
            (90061, "1d1h1m1s"),
        ]:
            with self.subTest(seconds=seconds):
                duration = datetime.timedelta(seconds=seconds)
                self.assertEqual(timedelta_format(duration), expected)

    def test_read_body_gives_up_on_huge_files(self):
        response = MagicMock()
        response.iter_content.return_value = [b"a" * 1048576] * 40
        self.assertEqual(_read_body(response), (-1, None))
        response.close.assert_called_once()


def resolve_to(*addresses):
    # getaddrinfo returns every address once for each type of socket
    results = [(None, None, None, "", (a, 0)) for a in addresses for _ in range(3)]
    return patch("socket.getaddrinfo", return_value=results)


class PublicAddressesTestCase(unittest.TestCase):
    def test_public(self):
        with resolve_to("93.184.216.34", "2606:4700::1111"):
            self.assertEqual(
                _public_addresses("https://example.com/"),
                ["93.184.216.34", "2606:4700::1111"],
            )

    def test_not_public(self):
        for address in (
            "10.0.0.1",
            "127.0.0.1",
            "169.254.169.254",
            "100.100.1.1",  # carrier-grade NAT and Tailscale
            "0.0.0.0",
            "224.0.0.1",
            "::1",
            "fe80::1",
            "fd7a:115c:a1e0::1",
            "ff02::1",
            "::ffff:10.0.0.1",
            "64:ff9b::a00:1",  # 10.0.0.1 through NAT64
        ):
            with (
                self.subTest(address=address),
                resolve_to("93.184.216.34", address),
                self.assertRaises(UrlSkipException),
            ):
                _public_addresses("https://example.com/")

    def test_pinned_addresses(self):
        for url, port in [
            ("http://example.com/", 80),
            ("https://example.com/", 443),
            ("https://example.com:8443/", 8443),
        ]:
            with self.subTest(url=url), resolve_to("93.184.216.34", "2606:4700::1111"):
                self.assertEqual(
                    _pin_addresses(url),
                    {CurlOpt.RESOLVE: [f"*:{port}:93.184.216.34,2606:4700::1111"]},
                )


class UrlInfoProcessorsTestCase(BotTestCase):
    config: ClassVar[dict] = {
        "includes": ["onebot.plugins.urlinfo", "onebot.plugins.users"],
        "onebot.plugins.urlinfo": {
            "youtube_api_key": "my-key",
            "ignored_channels": ["#quiet"],
            "ignored_nicks": ["otherbot"],
        },
        "onebot.plugins.urlinfo.urlmap": {"old.example.com": "new.example.com"},
        "cmd": "!",
    }

    @patch("irc3.plugins.storage.Storage")
    def setUp(self, mock):
        super().setUp()
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.callFTU(loop=loop)
        self.bot.db = MockDb()
        self.plugin = self.bot.get_plugin("onebot.plugins.urlinfo.UrlInfo")
        dns = patch("socket.getaddrinfo", return_value=PUBLIC_ADDRESS)
        dns.start()
        self.addCleanup(dns.stop)
        self.session = MagicMock()

    def process(self, url, *responses):
        self.session.get.side_effect = responses
        with patch_page_fetch(self.session):
            return self.plugin._process_url(self.session, url)

    # Messages

    def assertSent(self, lines):
        # irc3's version only supports a mocked event loop
        self.assertEqual(self.bot.sent, lines)

    def say(self, message, target="#chan", nick="bar", event="PRIVMSG"):
        """Send a message and wait for the bot to finish handling it"""

        async def dispatch():
            self.bot.dispatch(f":{nick}!foo@host {event} {target} :{message}")
            while tasks := asyncio.all_tasks() - {asyncio.current_task()}:
                await asyncio.wait(tasks, timeout=5)

        with patch("curl_cffi.requests.Session.get", side_effect=self.pages) as get:
            self.bot.loop.run_until_complete(dispatch())
        return get

    @staticmethod
    def pages(url, **kwargs):
        return make_page(f"Title of {url.rsplit('/', 1)[1]}")

    def test_message_with_url(self):
        self.say("look: https://example.com/a!")
        self.assertSent(["PRIVMSG #chan :“Title of a!”."])

    def test_message_with_multiple_urls(self):
        self.say("https://example.com/a https://example.com/b https://example.com/a")
        self.assertSent(["PRIVMSG #chan :(1) “Title of a” (2) “Title of b”."])

    def test_ignored_messages(self):
        url = "https://example.com/a"
        for kwargs in (
            {"target": "#quiet"},
            {"nick": "otherbot"},
            {"nick": self.bot.nick},
            {"event": "NOTICE"},
            {"target": self.bot.nick},
        ):
            with self.subTest(**kwargs):
                self.say(url, **kwargs).assert_not_called()
                self.assertSent([])

    def test_failing_url_does_not_stop_the_others(self):
        def process(session, url):
            if url.endswith("a"):
                raise RuntimeError
            return ["ok"]

        with patch.object(self.plugin, "_process_url", process):
            self.say("https://example.com/a https://example.com/b")
        self.assertSent(["PRIVMSG #chan :(2) ok."])

    def test_slow_page_does_not_block_the_bot(self):
        waiting, loaded = threading.Event(), threading.Event()

        def process(session, url):
            if url.endswith("slow"):
                waiting.set()
                # Only the event loop can finish this
                return ["slow" if loaded.wait(timeout=5) else "blocked"]
            return ["fast"]

        async def dispatch():
            for page in ("slow", "fast"):
                message = f"PRIVMSG #chan :https://example.com/{page}"
                self.bot.dispatch(f":bar!foo@host {message}")
            while not waiting.is_set():
                await asyncio.sleep(0.01)
            self.assertSent([])
            loaded.set()
            while tasks := asyncio.all_tasks() - {asyncio.current_task()}:
                await asyncio.wait(tasks, timeout=5)

        with patch.object(self.plugin, "_process_url", process):
            self.bot.loop.run_until_complete(dispatch())
        # Replies come in the order of the messages
        self.assertSent(["PRIVMSG #chan :slow.", "PRIVMSG #chan :fast."])

    # Generic pages

    def test_redirect(self):
        result = self.process(
            "https://example.com/a",
            make_response(status_code=302, url="https://example.com/b"),
            make_page("B"),
        )
        self.assertEqual(result, ["“B”"])
        self.assertEqual(
            [call.args[0] for call in self.session.get.call_args_list],
            ["https://example.com/a", "https://example.com/b"],
        )

    def test_redirect_to_private_address_is_not_followed(self):
        private = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.1", 0))]
        # The first URL is looked up for the check, and again for the fetch
        lookups = [PUBLIC_ADDRESS, PUBLIC_ADDRESS, private]
        with patch("socket.getaddrinfo", side_effect=lookups):
            result = self.process(
                "https://example.com/a",
                make_response(status_code=302, url="http://router.example.com/"),
            )
        self.assertIsNone(result)
        self.session.get.assert_called_once()

    def test_dns_rebinding(self):
        """A host that turns private between the check and the fetch is skipped"""
        private = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.1", 0))]
        with patch("socket.getaddrinfo", side_effect=[PUBLIC_ADDRESS, private]):
            self.assertIsNone(self.process("https://example.com/a", make_page("A")))
        self.session.get.assert_not_called()

    def test_redirect_loop(self):
        url = "https://example.com/a"
        redirects = [make_response(status_code=302, url=url) for _ in range(20)]
        self.assertEqual(self.process(url, *redirects), ["Too many redirects"])

    def test_urlmap(self):
        self.process("https://old.example.com/a", make_page("A"))
        self.assertEqual(
            self.session.get.call_args.args, ("https://new.example.com/a",)
        )

    def test_http_error(self):
        response = make_response(status_code=404, reason="Not Found")
        self.assertEqual(
            self.process("https://example.com/a", response),
            ["error: HTTP 404", "not found"],
        )

    def test_request_errors(self):
        url = "https://example.com/a"
        self.assertEqual(
            self.process(url, curl_exceptions.Timeout("slow")), ["Timeout"]
        )
        self.assertEqual(self.process(url, curl_exceptions.ConnectionError("down")), [])

    def test_page_without_title(self):
        response = make_response(b"<p>hi</p>", Content_Type="text/html")
        self.assertEqual(self.process("https://example.com/a", response), [])

    def test_files(self):
        for content_type, size, expected in [
            (
                "application/zip",
                2048,
                ["Content-Type:", "application/zip", "Filesize:", "2.0KiB"],
            ),
            ("image/png", 2048, []),
            ("application/pdf", 2048, []),
            (
                "image/png",
                6 * 1024**2,
                ["Content-Type:", "image/png", "Filesize:", "6.0MiB"],
            ),
        ]:
            with self.subTest(content_type=content_type, size=size):
                response = make_response(
                    Content_Type=content_type, Content_Length=str(size)
                )
                self.assertEqual(
                    self.process("https://example.com/a", response), expected
                )

    # YouTube

    def youtube(self, url, items):
        response = MagicMock(status_code=200)
        response.json.return_value = {"items": items}
        return self.process(url, response)

    def test_youtube(self):
        item = {
            "snippet": {"title": "Video", "channelTitle": "Channel"},
            "contentDetails": {"duration": "PT1H2M3S"},
        }
        for url in (
            "https://www.youtube.com/watch?v=abc",
            "https://youtu.be/abc",
            "https://www.youtube.com/shorts/abc",
        ):
            with self.subTest(url=url):
                self.assertEqual(
                    self.youtube(url, [item]), ["“Video” (1h2m3s) — Channel"]
                )
                params = self.session.get.call_args.kwargs["params"]
                self.assertEqual(params["id"], "abc")
                self.assertEqual(params["key"], "my-key")

    def test_youtube_video_not_found(self):
        self.assertEqual(self.youtube("https://youtu.be/abc", []), ["Video not found"])

    def test_youtube_errors(self):
        url = "https://youtu.be/abc"
        self.assertEqual(
            self.process(url, make_response(b"{}", status_code=403)),
            ["Got response code 403"],
        )
        self.assertEqual(
            self.process(url, make_response(b"<html>")),
            ["Invalid JSON response from YouTube API"],
        )

    def test_pages_that_are_not_youtube_videos(self):
        for url in (
            "https://www.youtube.com/@channel",
            "https://example.com/shorts/abc",
        ):
            with self.subTest(url=url):
                self.assertEqual(self.process(url, make_page("Page")), ["“Page”"])

    # Reddit

    def test_reddit_disabled(self):
        self.plugin.praw = None
        self.assertEqual(
            self.process("https://www.reddit.com/r/crypto"),
            ["Reddit support is not enabled, API key not provided"],
        )

    def test_reddit(self):
        subreddit = SimpleNamespace(display_name_prefixed="r/crypto")
        submission = SimpleNamespace(
            subreddit=subreddit, title="Not cryptocurrency", author="alice"
        )
        self.plugin.praw = MagicMock()
        self.plugin.praw.submission.return_value = submission
        self.plugin.praw.comment.return_value = SimpleNamespace(
            submission=submission, author=SimpleNamespace(name="bob")
        )
        post = "https://www.reddit.com/r/crypto/comments/7jrba2/not_cryptocurrency/"
        for url, expected in [
            (post, "/r/crypto: “Not cryptocurrency” by /u/alice"),
            (f"{post}de3ywos/", "/r/crypto comment by bob on “Not cryptocurrency”"),
            ("https://reddit.com/u/alice", "/u/alice on Reddit"),
            ("https://www.reddit.com/media?url=x", "Reddit"),
            ("https://www.reddit.com/", "Reddit"),
        ]:
            with self.subTest(url=url):
                self.assertEqual(" ".join(self.process(url)), expected)
        self.plugin.praw.submission.assert_called_once_with("7jrba2")
        self.plugin.praw.comment.assert_called_once_with("de3ywos")

    def test_reddit_errors(self):
        self.plugin.praw = MagicMock()
        url = "https://www.reddit.com/r/crypto/comments/7jrba2/title/"
        not_found = prawcore.exceptions.NotFound(MagicMock(status_code=404))
        for error, expected in [
            (not_found, "Subreddit not found"),
            (praw.exceptions.PRAWException("oops"), "Some exception occurred oops"),
        ]:
            with self.subTest(error=error):
                self.plugin.praw.submission.side_effect = error
                self.assertEqual(" ".join(self.process(url)), expected)

    # MediaWiki

    def test_mediawiki_html_login(self):
        self.session.get.side_effect = [
            make_response(b"{}"),  # no login token
            make_response(
                b'<form action="/login"><input name="wpLoginToken" value="t"></form>'
            ),
        ]
        self.session.post.return_value = make_response(b"Log out")

        self.plugin._mediawiki_login(
            self.session,
            "https://wiki.example.com/api.php",
            "user",
            "pass",
            "wiki.example.com",
        )

        [call] = self.session.post.call_args_list
        self.assertEqual(call.args, ("https://wiki.example.com/login",))
        self.assertEqual(call.kwargs["data"]["wpName"], "user")
        self.assertEqual(call.kwargs["data"]["wpPassword"], "pass")
        self.assertEqual(call.kwargs["data"]["wpLoginToken"], "t")
        self.assertIn("wiki.example.com", self.plugin.mediawiki_logged_in)

    def test_mediawiki_failed_html_login(self):
        self.session.get.side_effect = [
            make_response(b"{}"),
            make_response(b'<form action="/login"></form>'),
        ]
        self.session.post.return_value = make_response(b"Wrong password")

        self.plugin._mediawiki_login(
            self.session, "https://wiki.example.com/api.php", "u", "p", "wiki"
        )
        self.assertEqual(self.plugin.mediawiki_logged_in, set())

    def test_mediawiki_page_not_found(self):
        page = make_response(b'{"query": {"pages": {"-1": {}}}}')
        self.assertEqual(
            self.process("https://en.wikipedia.org/wiki/Nope", page),
            ["MediaWiki: Page not found"],
        )
