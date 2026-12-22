"""
test_plugin_spotify_commands
----------------------------

Tests for the commands of the Spotify plugin
"""

import asyncio
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlparse

import tekore as tk
from cryptography.fernet import Fernet

from onebot.testing import BotTestCase

from .test_plugin_users import MockDb

Playing = tk.model.CurrentlyPlayingType


def make_playing(playing_type, item=None):
    return SimpleNamespace(currently_playing_type=playing_type, item=item)


class SpotifyCommandsTestCase(BotTestCase):
    config: ClassVar[dict] = {
        "includes": ["onebot.plugins.spotify"],
        "onebot.plugins.spotify": {
            "client_id": "my-client-id",
            "client_secret": "my-secret",
            "redirect_url": "http://localhost:9123/callback",
            "http_port": 0,  # any free port
        },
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
        self.bot.db = MockDb({"foo@host": {"spotify_refresh_token": "old-token"}})
        self.plugin = self.bot.get_plugin("onebot.plugins.spotify.SpotifyPlugin")
        self.addCleanup(self.plugin.http_server.server_close)
        self.addCleanup(self.plugin.http_server.shutdown)
        self.bot.dispatch(":bar!foo@host JOIN #chan")
        loop.run_until_complete(asyncio.sleep(0))

    def assertSent(self, lines):
        # irc3's version only supports a mocked event loop
        self.assertEqual(self.bot.sent, lines)

    def send(self, message):
        """Send a message and wait for the bot to finish handling it"""

        async def dispatch():
            self.bot.dispatch(f":bar!foo@host PRIVMSG #chan :{message}")
            await asyncio.sleep(0)  # events are handled on the next iteration
            while tasks := asyncio.all_tasks() - {asyncio.current_task()}:
                await asyncio.wait(tasks, timeout=5)

        self.bot.loop.run_until_complete(dispatch())

    def sp(self, playing):
        """Run !sp while Spotify reports that this is playing"""
        self.plugin.tk_cred = MagicMock()
        self.plugin.tk_cred.refresh_user_token.return_value = SimpleNamespace(
            refresh_token="new-token"
        )
        with patch.object(
            tk.Spotify, "playback_currently_playing", AsyncMock(return_value=playing)
        ):
            self.send("!sp")

    def test_track(self):
        track = SimpleNamespace(
            name="Song",
            artists=[SimpleNamespace(name="One"), SimpleNamespace(name="Two")],
            album=SimpleNamespace(name="Album", release_date="1999-01-02"),
            uri="spotify:track:abc",
        )
        self.sp(make_playing(Playing.track, track))
        self.assertSent(
            [
                (
                    "PRIVMSG #chan :bar is playing "
                    "One, Two - “Song” (“Album”) (1999) (spotify:track:abc)"
                )
            ]
        )

    def test_refreshed_token_is_stored(self):
        self.sp(None)
        self.plugin.tk_cred.refresh_user_token.assert_called_once_with("old-token")
        self.assertEqual(self.bot.db["foo@host"]["spotify_refresh_token"], "new-token")

    def test_episode(self):
        episode = SimpleNamespace(name="Pilot", show=SimpleNamespace(name="Podcast"))
        self.sp(make_playing(Playing.episode, episode))
        self.assertSent(
            ["PRIVMSG #chan :bar is listening to episode “Pilot” from “Podcast”"]
        )

    def test_ad(self):
        self.sp(make_playing(Playing.ad, SimpleNamespace()))
        self.assertSent(["PRIVMSG #chan :You're playing an ad!"])

    def test_unknown_type(self):
        self.sp(make_playing(Playing.unknown, SimpleNamespace()))
        [line] = self.bot.sent
        self.assertIn("bar is listening to something, but I don't know what", line)

    def test_nothing_playing(self):
        for playing in (None, make_playing(Playing.track)):
            with self.subTest(playing=playing):
                self.sp(playing)
                self.assertSent(
                    ["PRIVMSG #chan :bar is not playing anything at the moment."]
                )

    def test_not_logged_in(self):
        self.bot.db = MockDb()
        self.bot.get_user("bar").database = self.bot.db
        self.send("!sp")
        self.assertSent(["PRIVMSG #chan :Log in with spotify first via setspotifyuser"])

    def test_setspotifyuser(self):
        self.send("!setspotifyuser")

        private, public = self.bot.sent
        self.assertEqual(
            public, "PRIVMSG #chan :I've sent you a PRIVMSG with instructions"
        )
        prefix = "PRIVMSG bar :Authorize me here: "
        self.assertTrue(private.startswith(prefix))
        query = parse_qs(urlparse(private.removeprefix(prefix)).query)
        self.assertEqual(query["client_id"], ["my-client-id"])
        self.assertEqual(query["redirect_uri"], ["http://localhost:9123/callback"])
        self.assertEqual(query["scope"], ["user-read-currently-playing"])
        nick = Fernet(self.plugin.key).decrypt(query["state"][0].encode())
        self.assertEqual(nick, b"bar")
