"""
======================================================
:mod:`onebot.plugins.spotify` Spotify now playing plugin for OneBot
======================================================

..
    >>> import tempfile
    >>> fd = tempfile.NamedTemporaryFile(prefix='irc3', suffix='.json')
    >>> json_file = fd.name
    >>> fd.close()

Usage::

    >>> from onebot.testing import IrcBot, patch
    >>> bot = IrcBot(**{
    ...     'onebot.plugins.spotify': {'client_id': 'foo',
    ...                                'client_secret': 'bar',
    ...                                'redirect_uri': 'http://localhost:9123/callback'},
    ...     'cmd': '!',
    ...     'storage': 'json://%(json_file)s' % {'json_file' : json_file}
    ... })
    >>> bot.include('onebot.plugins.spotify')

"""

import asyncio
import threading
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar, Self
from urllib.parse import parse_qs

import irc3
import tekore as tk
from cryptography.fernet import Fernet, InvalidToken
from irc3.plugins.command import command

from onebot.text import shorten, single_line

# Leaves room in the 512 bytes of an IRC message for the user's nick, the
# target, and the prefix that the server adds when relaying it.
MAX_CONTENT_BYTES = 380
# At most three names go in a reply, so this always fits MAX_CONTENT_BYTES.
MAX_NAME_BYTES = 100


def _format_track(track) -> str:
    """Describe a track on a single line that fits in one IRC message"""
    artists = single_line(", ".join(artist.name for artist in track.artists))
    name = single_line(track.name)
    album = single_line(track.album.name)

    def render(artists, name, album):
        content = f"{artists} - “{name}”"
        if album != name:
            content += f" (“{album}”)"
        return f"{content} ({track.album.release_date[:4]}) ({track.uri})"

    content = render(artists, name, album)
    if len(content.encode()) > MAX_CONTENT_BYTES:
        content = render(*(shorten(s, MAX_NAME_BYTES) for s in (artists, name, album)))
    return content


def _format_episode(episode) -> str:
    """Describe a podcast episode on a single line that fits in one IRC message"""
    name = shorten(single_line(episode.name), 200)
    show = shorten(single_line(episode.show.name), MAX_NAME_BYTES)
    return f"episode “{name}” from “{show}”"


@irc3.plugin
class SpotifyPlugin:
    """Plugin to provide:

    * now playing functionality
    """

    requires: ClassVar[list[str]] = [
        "irc3.plugins.command",
        "onebot.plugins.users",
    ]

    def __init__(self, bot):
        """Initialise the plugin"""
        self.bot = bot
        self.log = bot.log.getChild(__name__)
        self.config = bot.config.get(__name__, {})
        client_secret = self.config.get("client_secret")
        client_id = self.config.get("client_id")
        redirect_url = self.config.get("redirect_url")
        self.key = Fernet.generate_key()
        server_address = (
            self.config.get("http_host", "localhost"),
            int(self.config.get("http_port", 9123)),
        )
        server = SpotifyResponseServer
        server.key = self.key
        server.bot = bot
        self.tk_cred = server.tk_cred = tk.RefreshingCredentials(
            client_id, client_secret, redirect_url
        )
        self.http_server = ThreadingHTTPServer(server_address, server)
        self.server_thread = threading.Thread(target=self.http_server.serve_forever)
        self.server_thread.daemon = True
        self.server_thread.start()

        # Tekore sender
        self.sender = tk.AsyncSender()

    @command
    async def sp(self, mask, target, args):
        """
        Show currently playing track via Spotify. Needs to be authed.

            %%sp
        """
        token = await self.get_spotify_token(mask.nick)
        if not token:
            return "Log in with spotify first via setspotifyuser"
        spotify = tk.Spotify(token, sender=self.sender, asynchronous=True)
        currently_playing = await spotify.playback_currently_playing()

        if currently_playing is None or currently_playing.item is None:
            return f"{mask.nick} is not playing anything at the moment."

        playing_type = currently_playing.currently_playing_type
        if playing_type == tk.model.CurrentlyPlayingType.track:
            response = f"{mask.nick} is playing "
            content = _format_track(currently_playing.item)
            return response + self.bot.redact_nicks(content, target=target)
        elif playing_type == tk.model.CurrentlyPlayingType.ad:
            return "You're playing an ad!"
        elif playing_type == tk.model.CurrentlyPlayingType.episode:
            response = f"{mask.nick} is listening to "
            content = _format_episode(currently_playing.item)
            return response + self.bot.redact_nicks(content, target=target)
        else:
            response = f"{mask.nick} is listening to "
            content = f"something, but I don't know what (type: {playing_type})"
            return response + self.bot.redact_nicks(content, target=target)

    async def get_spotify_token(self, nick):
        user = self.bot.get_user(nick)
        if not user:
            return None
        result = await user.get_setting("spotify_refresh_token")
        if not result:
            return None
        new_token = self.tk_cred.refresh_user_token(result)
        await user.set_setting("spotify_refresh_token", new_token.refresh_token)
        return new_token

    @command
    def setspotifyuser(self, mask, target, args):
        """
        Sets the lastfm username of the user

            %%setspotifyuser
        """
        fernet = Fernet(self.key)
        state = fernet.encrypt(mask.nick.encode()).decode()

        auth_url = self.tk_cred.user_authorisation_url(
            scope=tk.scope.user_read_currently_playing,
            state=state,
        )

        self.bot.privmsg(mask.nick, f"Authorize me here: {auth_url}")
        return "I've sent you a PRIVMSG with instructions"

    @classmethod
    def reload(cls, old: Self) -> Self:  # pragma: no cover
        old.http_server.shutdown()
        old.server_thread.join()
        newinstance = cls(old.bot)
        newinstance.key = old.key
        return newinstance

    def __del__(self) -> None:  # pragma: no cover
        self.http_server.shutdown()
        self.server_thread.join()


class SpotifyResponseServer(BaseHTTPRequestHandler):
    key: bytes
    tk_cred: tk.RefreshingCredentials
    bot: irc3.IrcBot
    # Only used to answer a replayed code; old ones are of no interest,
    # so the oldest fall off rather than growing for the bot's lifetime.
    seen: ClassVar[deque[str]] = deque(maxlen=100)

    def do_GET(self):
        """Handle GET requests"""
        self.close_connection = True

        print(f"Request: {self.path}")
        if self.path.startswith("/callback?"):
            self._do_callback()
        else:
            self.send_error(404)

    def _do_callback(self):
        self.tk_cred.request_client_token()
        fernet = Fernet(self.key)
        code = tk.parse_code_from_url(self.path)
        if code in self.seen:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Processed your token already")
            return
        try:
            qs = self.path[len("/callback?") :]
            params = parse_qs(qs)
            # Generous ttl: logging into Spotify and approving the scopes
            # takes a lot longer than it does to click the link.
            nick = fernet.decrypt(params["state"][0].encode(), ttl=600).decode()
            user = self.bot.get_user(nick)
            if user is None:
                self.send_error(
                    404,
                    message="I lost track of you, say something to me on IRC "
                    "and run the command again",
                )
                return
            user_token = self.tk_cred.request_user_token(code)
            # Block until the token is actually stored: we're on a request
            # thread, not the bot's event loop, so waiting here is safe and
            # keeps the success response honest.
            asyncio.run_coroutine_threadsafe(
                user.set_setting("spotify_refresh_token", user_token.refresh_token),
                self.bot.loop,
            ).result(timeout=30)
        except InvalidToken:
            self.send_error(403, message="Token expired, try again")
        except tk.BadRequest as e:
            self.send_error(500, message=f"exception: {e}")
        except Exception as e:
            self.bot.log.exception("Failed to handle Spotify callback")
            self.send_error(500, message=f"exception: {e}")
        else:
            self.seen.append(code)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Stored your token")
