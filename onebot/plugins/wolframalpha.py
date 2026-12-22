"""
======================================================
:mod:`onebot.plugins.wolframalpha` WolframAlpha queries
======================================================

Usage::

    >>> from onebot.testing import IrcBot, patch
    >>> bot = IrcBot(**{
    ...     'onebot.plugins.wolframalpha': {
    ...         'appid': '12AB34-12345689XA'
    ...     },
    ...     'cmd': '!',
    ... })
    >>> bot.include('onebot.plugins.wolframalpha')

"""

import urllib.parse
from typing import ClassVar

import irc3
import requests
from irc3.plugins.command import command

WOLFRAM_API_URL = "https://api.wolframalpha.com/v1/result"


@irc3.plugin
class WolframAlphaPlugin:
    """Plugin to provide:

    * Wolfram Alpha queries from IRC
    """

    requires: ClassVar[list[str]] = [
        "irc3.plugins.command",
    ]

    def __init__(self, bot):
        """Initialise the plugin"""
        self.bot = bot
        self.log = bot.log.getChild(__name__)
        self.config = bot.config.get(__name__, {})
        self.appid = self.config["appid"]

    @command
    def wa(self, mask, target, args):
        """Queries the Wolfram|Alpha engine

        %%wa <query>...
        """
        question = " ".join(args["<query>"])
        self.log.info("Got Wolfram|Alpha question '%s'", question)
        try:
            response = requests.get(
                WOLFRAM_API_URL,
                params={
                    "appid": self.appid,
                    "i": question,
                    "units": "metric",
                },
                timeout=10,
            )
            response.raise_for_status()
            return f"{mask.nick}: {self.bot.redact_nicks(response.text, target=target)}"
        except requests.exceptions.HTTPError as e:
            assert e.response is not None
            if e.response.status_code == 501:
                self.log.info("no short answer for '%s'", question)
                return (
                    "No short answer available. See "
                    "https://www.wolframalpha.com/input/?i="
                    f"{urllib.parse.quote(question)}"
                )

            self.log.exception("HTTP error for question: '%s'", question)
            return f"HTTP error {e.response.status_code}"
        except requests.exceptions.Timeout:
            self.log.error("Request timed out")
            return "Request timed out"
        except requests.exceptions.RequestException:
            self.log.error(f"Request '{question}' failed")
            return "Request failed"

    @classmethod
    def reload(cls, old):  # pragma: no cover
        """Reload this module"""
        return cls(old.bot)
