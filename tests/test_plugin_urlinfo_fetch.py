"""
test_plugin_urlinfo_fetch
-------------------------

Tests that fetch pages from a local server, to cover how urlinfo uses curl
"""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar
from unittest.mock import patch

import requests

from onebot.plugins.urlinfo import _public_addresses
from onebot.testing import BotTestCase

PUBLIC_ADDRESS = [(None, None, None, "", ("93.184.216.34", 0))]


def local_address(url):
    """Check the URL as usual, but send curl to the local server"""
    with patch("socket.getaddrinfo", return_value=PUBLIC_ADDRESS):
        _public_addresses(url)
    return ["127.0.0.1"]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.seen.append((self.path, dict(self.headers)))
        getattr(self, "page_" + self.path.strip("/").replace("-", "_"))()

    def reply(self, body=b"", status=200, length=True, **headers):
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key.replace("_", "-"), value)
        if length:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def page_title(self):
        self.reply(b"<title>Hello</title>", Content_Type="text/html")

    def page_no_length(self):
        # Long enough to need several chunks, which split some characters
        body = "<title>Hello</title>" + "€" * 200_000 + "<p>end</p>"
        self.reply(body.encode(), length=False, Content_Type="text/html")

    def page_redirect(self):
        self.reply(status=302, Location="/title", Set_Cookie="seen=yes; Path=/")

    def page_to_file(self):
        self.reply(status=302, Location="file:///etc/passwd")

    def page_missing(self):
        self.reply(status=404)

    def page_slow(self):
        time.sleep(self.server.delay)

    def log_message(self, *args):
        pass


class UrlInfoFetchTestCase(BotTestCase):
    config: ClassVar[dict] = {"includes": ["onebot.plugins.urlinfo"], "cmd": "!"}

    def setUp(self):
        super().setUp()
        self.callFTU()
        self.plugin = self.bot.get_plugin("onebot.plugins.urlinfo.UrlInfo")
        self.session = requests.Session()
        self.addCleanup(self.session.close)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.seen = []
        self.server.delay = 6
        # This host doesn't exist, so curl only gets there if it uses our lookup
        self.base = f"http://web.invalid:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def process(self, path):
        """Process a page of the local server"""
        with patch("onebot.plugins.urlinfo._public_addresses", local_address):
            return self.plugin._process_url(self.session, self.base + path)

    def test_looks_like_a_browser_with_our_user_agent(self):
        self.assertEqual(self.process("/title"), ["“Hello”"])
        [(_path, headers)] = self.server.seen
        self.assertEqual(headers["User-Agent"], "script:onebot:irc")
        self.assertIn("nl-NL", headers["Accept-Language"])
        self.assertIn("Sec-Fetch-Mode", headers)

    def test_body_without_length(self):
        with patch.object(
            self.plugin, "_extract_title_from_content", side_effect=lambda c: [c]
        ):
            [content] = self.process("/no-length")
        self.assertEqual(content.count("€"), 200_000)
        self.assertTrue(content.endswith("<p>end</p>"))

    def test_redirect_keeps_cookies(self):
        self.assertEqual(self.process("/redirect"), ["“Hello”"])
        self.assertEqual(
            [path for path, _ in self.server.seen], ["/redirect", "/title"]
        )
        self.assertEqual(self.server.seen[1][1]["Cookie"], "seen=yes")
        self.assertEqual(self.session.cookies.get("seen"), "yes")

    def test_redirect_to_file_is_not_followed(self):
        self.assertIsNone(self.process("/to-file"))

    def test_private_address_is_not_fetched(self):
        url = f"http://127.0.0.1:{self.server.server_port}/title"
        self.assertIsNone(self.plugin._process_url(self.session, url))
        self.assertEqual(self.server.seen, [])

    def test_error_status(self):
        self.assertEqual(self.process("/missing"), ["error: HTTP 404", "not found"])

    def test_timeout(self):
        start = time.monotonic()
        self.assertEqual(self.process("/slow"), ["Timeout"])
        self.assertLess(time.monotonic() - start, self.server.delay)

    def test_page_and_check_agree_on_the_host(self):
        """The host that gets checked must be the host that gets fetched"""
        port = self.server.server_port
        with patch(
            "onebot.plugins.urlinfo.socket.getaddrinfo",
            return_value=PUBLIC_ADDRESS,
        ) as lookup:
            self.plugin._process_url(
                self.session, f"http://127.0.0.1:{port}\\@checked.invalid/title"
            )
        self.assertEqual(lookup.call_args.args[0], "checked.invalid")
        self.assertEqual(self.server.seen, [])
