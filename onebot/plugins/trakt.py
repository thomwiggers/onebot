"""
======================================================
:mod:`onebot.plugins.trakt` Trakt.TV plugin for OneBot
======================================================

..
    >>> import tempfile
    >>> fd = tempfile.NamedTemporaryFile(prefix='irc3', suffix='.json')
    >>> json_file = fd.name
    >>> fd.close()

Usage::

    >>> from onebot.testing import IrcBot, patch
    >>> bot = IrcBot(**{
    ...     'onebot.plugins.trakt': {'client_id': 'foo',
    ...                              'api_secret': 'bar'},
    ...     'cmd': '!',
    ...     'storage': 'json://%(json_file)s' % {'json_file' : json_file}
    ... })
    >>> bot.include('onebot.plugins.trakt')

"""

import asyncio
from typing import ClassVar, Self

import irc3
import requests
from irc3.plugins.command import command


@irc3.plugin
class TrakttvPlugin:
    """Plugin to provide:

    * now watching functionality
    """

    requires: ClassVar[list[str]] = ["irc3.plugins.command", "onebot.plugins.users"]

    def __init__(self, bot):
        """Initialise the plugin"""
        self.bot = bot
        self.log = bot.log.getChild(__name__)
        self.config = bot.config.get(__name__, {})
        self.client_id = self.config["client_id"]

    @command
    def nw(self, mask, target, args):
        """Shows what you are currently watching via Trakt.tv

        %%nw [<user>]
        """
        if target == self.bot.nick:
            target = mask.nick

        async def wrap():
            response = await self.now_watching_response(mask, args)
            self.log.debug(response)
            if response.startswith(mask.nick):
                content = response[len(mask.nick) :]
                msg = mask.nick + self.bot.redact_nicks(content, target=target)
            else:
                msg = self.bot.redact_nicks(response, target=target)
            self.bot.privmsg(target, msg)

        asyncio.ensure_future(wrap())

    @command
    async def settraktuser(self, mask, target, args):
        """Sets the trakttv username of the user

        %%settraktuser <trakttvnick>
        """
        self.log.info("Storing trakt user %s for %s", args["<trakttvnick>"], mask.nick)
        await self.bot.get_user(mask.nick).set_setting(
            "trakttvnick", args["<trakttvnick>"]
        )
        self.bot.privmsg(
            target,
            "Ok, so you are https://trakt.tv/users/{username}".format(
                username=args["<trakttvnick>"]
            ),
        )

    async def now_watching_response(self, mask, args):
        """Return appropriate response to np request"""
        trakt_user = args["<user>"]
        if not trakt_user:
            trakt_user = await self.get_trakt_nick(mask.nick)
        user = mask.nick

        try:
            request = await asyncio.to_thread(
                requests.get,
                f"https://api.trakt.tv/users/{trakt_user}/watching",
                headers={
                    "Content-Type": "application/json",
                    "trakt-api-version": "2",
                    "trakt-api-key": self.client_id,
                },
                timeout=10,
            )
        except requests.RequestException:
            self.log.exception("Could not reach Trakt.tv")
            return f"{user} Could not reach Trakt.tv"
        response = [user]
        if args["<user>"]:
            response.append(f"({trakt_user} on Trakt.tv)")
        if request.status_code == 204:
            response.append("You're not playing anything")
        elif request.status_code == 200:
            try:
                data = request.json()
                response.append("is now watching")
                if data["type"] == "episode":
                    response.append(data["show"]["title"])
                    response.append("—")
                    response.append(
                        "S{:02}E{:02}".format(
                            data["episode"]["season"], data["episode"]["number"]
                        )
                    )
                    response.append("—")
                    response.append(data["episode"]["title"])
                elif data["type"] == "movie":
                    response.append(data["movie"]["title"])
                    response.append("({})".format(data["movie"]["year"]))
                else:
                    response.append("something I don't understand")
            except (ValueError, KeyError):
                return "Something went wrong"
        else:
            response.append(
                "Something went wrong. "
                "Is your account set to private? "
                f"Status code: {request.status_code}"
            )
        return " ".join(response)

    async def get_trakt_nick(self, nick):
        """Gets the trakt.tv nick associated with a user from the database"""
        user = self.bot.get_user(nick)
        if user:
            result = await user.get_setting("trakttvnick", nick)
            return result
        else:  # pragma: no cover
            return nick

    @classmethod
    def reload(cls, old: Self) -> Self:  # pragma: no cover
        return cls(old.bot)
