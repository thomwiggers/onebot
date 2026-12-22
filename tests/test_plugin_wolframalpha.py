"""
test_plugin_wolframalpha
------------------------

Tests for the Wolfram|Alpha plugin
"""

from typing import ClassVar
from unittest.mock import patch

import requests

from onebot.testing import BotTestCase


def make_response(status_code=200, text=""):
    response = requests.Response()
    response.status_code = status_code
    response.encoding = "utf-8"
    response._content = text.encode()
    return response


class WolframAlphaPluginTestCase(BotTestCase):
    config: ClassVar[dict] = {
        "includes": ["onebot.plugins.wolframalpha", "onebot.plugins.users"],
        "onebot.plugins.wolframalpha": {"appid": "my-app-id"},
        "irc3.plugins.command": {"antiflood": False},
        "cmd": "!",
    }

    @patch("irc3.plugins.storage.Storage")
    def setUp(self, mock):
        super().setUp()
        self.callFTU()

    def ask(self, **kwargs):
        with patch("requests.get", **kwargs) as get:
            self.bot.dispatch(":bar!foo@host PRIVMSG #chan :!wa 1 mile & more")
        return get

    def test_answer(self):
        get = self.ask(return_value=make_response(text="1.609 km"))

        self.assertSent(["PRIVMSG #chan :bar: 1.609 km"])
        params = get.call_args.kwargs["params"]
        self.assertEqual(
            params, {"appid": "my-app-id", "i": "1 mile & more", "units": "metric"}
        )
        self.assertIsNotNone(get.call_args.kwargs.get("timeout"))

    def test_no_short_answer(self):
        self.ask(return_value=make_response(501))
        self.assertSent(
            [
                (
                    "PRIVMSG #chan :No short answer available. See "
                    "https://www.wolframalpha.com/input/?i=1%20mile%20%26%20more"
                )
            ]
        )

    def test_http_error(self):
        self.ask(return_value=make_response(403))
        self.assertSent(["PRIVMSG #chan :HTTP error 403"])

    def test_timeout(self):
        self.ask(side_effect=requests.Timeout)
        self.assertSent(["PRIVMSG #chan :Request timed out"])

    def test_connection_error(self):
        self.ask(side_effect=requests.ConnectionError)
        self.assertSent(["PRIVMSG #chan :Request failed"])
