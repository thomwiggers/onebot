"""
test_plugin_trakt
-----------------

Tests for the Trakt.tv plugin
"""

import asyncio
import json
from typing import ClassVar
from unittest.mock import patch

import requests

from onebot.testing import BotTestCase

from .test_plugin_users import MockDb

EPISODE = {
    "type": "episode",
    "show": {"title": "The Wire"},
    "episode": {"season": 1, "number": 2, "title": "The Detail"},
}
MOVIE = {"type": "movie", "movie": {"title": "Sneakers", "year": 1992}}


def make_response(status_code=200, text=""):
    response = requests.Response()
    response.status_code = status_code
    response.encoding = "utf-8"
    response._content = text.encode()
    return response


class TraktPluginTestCase(BotTestCase):
    config: ClassVar[dict] = {
        "includes": ["onebot.plugins.trakt"],
        "onebot.plugins.trakt": {"client_id": "my-client-id"},
        "onebot.plugins.users": {"identify_by": "mask"},
        "irc3.plugins.command": {"antiflood": False},
        "cmd": "!",
    }

    @patch("irc3.plugins.storage.Storage")
    def setUp(self, mock):
        super().setUp()
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.callFTU(loop=loop)
        self.bot.db = MockDb()
        self.bot.dispatch(":bar!foo@host JOIN #chan")
        loop.run_until_complete(asyncio.sleep(0))

    def assertSent(self, lines):
        # irc3's version only supports a mocked event loop
        self.assertEqual(self.bot.sent, lines)

    def send(self, message, target="#chan", **kwargs):
        """Send a message and wait for the bot to finish handling it"""

        async def dispatch():
            self.bot.dispatch(f":bar!foo@host PRIVMSG {target} :{message}")
            await asyncio.sleep(0)  # events are handled on the next iteration
            while tasks := asyncio.all_tasks() - {asyncio.current_task()}:
                await asyncio.wait(tasks, timeout=5)

        with patch("requests.get", **kwargs) as get:
            self.bot.loop.run_until_complete(dispatch())
        return get

    def test_episode(self):
        get = self.send("!nw", return_value=make_response(text=json.dumps(EPISODE)))

        self.assertSent(
            ["PRIVMSG #chan :bar is now watching The Wire — S01E02 — The Detail"]
        )
        self.assertEqual(
            get.call_args.args, ("https://api.trakt.tv/users/bar/watching",)
        )
        headers = get.call_args.kwargs["headers"]
        self.assertEqual(headers["trakt-api-key"], "my-client-id")
        self.assertIsNotNone(get.call_args.kwargs.get("timeout"))

    def test_movie_of_other_user(self):
        get = self.send(
            "!nw someone", return_value=make_response(text=json.dumps(MOVIE))
        )

        self.assertSent(
            ["PRIVMSG #chan :bar (someone on Trakt.tv) is now watching Sneakers (1992)"]
        )
        self.assertEqual(
            get.call_args.args, ("https://api.trakt.tv/users/someone/watching",)
        )

    def test_private_message_is_answered_privately(self):
        self.send(
            "!nw", target=self.bot.nick, return_value=make_response(status_code=204)
        )
        self.assertSent(["PRIVMSG bar :bar You're not playing anything"])

    def test_unknown_type(self):
        self.send("!nw", return_value=make_response(text='{"type": "opera"}'))
        self.assertSent(
            ["PRIVMSG #chan :bar is now watching something I don't understand"]
        )

    def test_unusable_response(self):
        for text in ("<html>", "{}"):
            with self.subTest(text=text):
                self.send("!nw", return_value=make_response(text=text))
                self.assertSent(["PRIVMSG #chan :Something went wrong"])

    def test_http_error(self):
        self.send("!nw", return_value=make_response(401))
        self.assertSent(
            [
                (
                    "PRIVMSG #chan :bar Something went wrong. "
                    "Is your account set to private? Status code: 401"
                )
            ]
        )

    def test_unreachable(self):
        self.send("!nw", side_effect=requests.ConnectionError)
        self.assertSent(["PRIVMSG #chan :bar Could not reach Trakt.tv"])

    def test_settraktuser(self):
        self.send("!settraktuser sofa")
        self.assertSent(["PRIVMSG #chan :Ok, so you are https://trakt.tv/users/sofa"])

        get = self.send("!nw", return_value=make_response(204))
        self.assertEqual(
            get.call_args.args, ("https://api.trakt.tv/users/sofa/watching",)
        )
