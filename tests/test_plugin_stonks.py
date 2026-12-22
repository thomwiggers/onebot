"""
test_plugin_stonks
------------------

Tests for the stonks plugin
"""

import json
from typing import ClassVar
from unittest.mock import patch

import requests

from onebot.plugins.stonks import NOT_FOUND_MSG
from onebot.testing import BotTestCase


def make_response(status_code=200, text=""):
    response = requests.Response()
    response.status_code = status_code
    response.encoding = "utf-8"
    response._content = text.encode()
    return response


def make_quote(**kwargs):
    """The part of a Yahoo Finance response that the plugin reads"""
    meta = {
        "currency": "EUR",
        "fullExchangeName": "Amsterdam",
        "regularMarketPrice": 1256.8,
        "regularMarketChangePercent": 1.258,
        "shortName": "ASML HOLDING",
        "priceHint": 2,
        "currentTradingPeriod": {
            "pre": {"start": 1000, "end": 1000},
            "regular": {"start": 1000, "end": 2000},
            "post": {"start": 2000, "end": 2000},
        },
    }
    data = {"chart": {"result": [{"meta": meta | kwargs}], "error": None}}
    return make_response(text=json.dumps(data))


class StonksPluginTestCase(BotTestCase):
    config: ClassVar[dict] = {
        "includes": ["onebot.plugins.stonks", "onebot.plugins.users"],
        "irc3.plugins.command": {"antiflood": False},
        "cmd": "!",
    }

    @patch("irc3.plugins.storage.Storage")
    def setUp(self, mock):
        super().setUp()
        self.callFTU()

    def stonk(self, symbol="ASML.AS", now=1500, **kwargs):
        with (
            patch("requests.get", **kwargs) as get,
            patch("onebot.plugins.stonks.time.time", return_value=now),
        ):
            self.bot.dispatch(f":bar!foo@host PRIVMSG #chan :!stonk {symbol}")
        return get

    def test_rising(self):
        get = self.stonk(return_value=make_quote())

        self.assertSent(
            ["PRIVMSG #chan :ASML HOLDING, €1256.80, +1.26%, Amsterdam (REGULAR)"]
        )
        self.assertTrue(get.call_args.args[0].endswith("/chart/ASML.AS"))
        self.assertIsNotNone(get.call_args.kwargs.get("timeout"))

    def test_falling_after_hours(self):
        self.stonk(now=2500, return_value=make_quote(regularMarketChangePercent=-2.98))
        self.assertSent(
            ["PRIVMSG #chan :ASML HOLDING, €1256.80, -2.98%, Amsterdam (CLOSED)"]
        )

    def test_other_currency(self):
        self.stonk(return_value=make_quote(currency="SEK", priceHint=4))
        self.assertSent(
            ["PRIVMSG #chan :ASML HOLDING, SEK 1256.8000, +1.26%, Amsterdam (REGULAR)"]
        )

    def test_symbol_cannot_change_the_url(self):
        get = self.stonk(symbol="../^AEX?a", return_value=make_quote())
        self.assertTrue(get.call_args.args[0].endswith("/chart/..%2F%5EAEX%3Fa"))

    def test_not_found(self):
        self.stonk(return_value=make_response(404))
        self.assertSent([f"PRIVMSG #chan :{NOT_FOUND_MSG}"])

    def test_unexpected_response(self):
        for text in ("<html></html>", "{}", '{"chart": {"result": null}}'):
            with self.subTest(text=text):
                self.stonk(return_value=make_response(text=text))
                self.assertSent(
                    ["PRIVMSG #chan :Unexpected response from Yahoo Finance"]
                )

    def test_http_error(self):
        self.stonk(return_value=make_response(429))
        self.assertSent(["PRIVMSG #chan :Error when fetching from Yahoo Finance"])

    def test_unreachable(self):
        self.stonk(side_effect=requests.ConnectionError)
        self.assertSent(["PRIVMSG #chan :Error when fetching from Yahoo Finance"])
