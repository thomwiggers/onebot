"""
================================================
:mod:`onebot.plugins.stonks`
================================================

This plugin allows to query stonks
"""

import logging
import time
from typing import ClassVar, Self
from urllib.parse import quote

import irc3
import requests
from irc3.plugins.command import command

logger = logging.getLogger(__name__)


API_URL = "https://query1.finance.yahoo.com/v8/finance/chart/"
NOT_FOUND_MSG = "Symbol not found (perhaps try a variant symbol like .AS?)"
CURRENCY_SYMBOLS = {"EUR": "€", "GBP": "£", "USD": "$"}


def market_state(periods, now):
    """Tell in which of Yahoo's trading periods we are

    >>> periods = {"pre": {"start": 1, "end": 2}, "regular": {"start": 2, "end": 3}}
    >>> market_state(periods, 2)
    'REGULAR'
    >>> market_state(periods, 3)
    'CLOSED'
    """
    for name, period in periods.items():
        if period["start"] <= now < period["end"]:
            return name.upper()
    return "CLOSED"


def stonks(symbol):
    try:
        response = requests.get(
            API_URL + quote(symbol, safe=""),
            headers={"User-agent": "Mozilla/5.0"},
            params={"range": "1d", "interval": "1d"},
            timeout=10,
        )
    except requests.RequestException:
        logger.exception("could not reach yahoo finance")
        return "Error when fetching from Yahoo Finance"
    if response.status_code == requests.codes.not_found:
        return NOT_FOUND_MSG
    if response.status_code != requests.codes.ok:
        return "Error when fetching from Yahoo Finance"

    try:
        stock = response.json()["chart"]["result"][0]["meta"]
        currency = stock["currency"]
        currency = CURRENCY_SYMBOLS.get(currency, f"{currency} ")
        price = f"{stock['regularMarketPrice']:.{stock['priceHint']}f}"
        state = market_state(stock["currentTradingPeriod"], time.time())
        return (
            f"{stock['shortName']}, "
            f"{currency}{price}, "
            f"{stock['regularMarketChangePercent']:+.2f}%, "
            f"{stock['fullExchangeName']} ({state})"
        )
    except (ValueError, KeyError, IndexError, TypeError):
        logger.exception("problem with response from yahoo finance")
        return "Unexpected response from Yahoo Finance"


@irc3.plugin
class StonksPlugin:
    """Stonks Plugin"""

    requires: ClassVar[list[str]] = [
        "irc3.plugins.command",
    ]

    def __init__(self, bot):
        """Initialise the plugin"""
        self.bot = bot
        self.log = bot.log.getChild(__name__)
        self.config = bot.config.get(__name__, {})

    @command
    def stonk(self, _mask, target, args):
        """Check the value of your stonks.

        %%stonk <symbol>
        """
        symbol = args["<symbol>"]
        return self.bot.redact_nicks(stonks(symbol), target=target)

    @classmethod
    def reload(cls, old: Self) -> Self:  # pragma: no cover
        return cls(old.bot)
