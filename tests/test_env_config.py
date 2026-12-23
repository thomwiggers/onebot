"""Check that secrets can be set through environment variables.

irc3 does the work, but deployments rely on it, so notice if it changes.
"""

import os
from unittest.mock import patch

import pytest

from onebot import run


def load_config(tmp_path, ini, env):
    """Run onebot on a config file, and return the config the bot gets"""
    path = tmp_path / "config.ini"
    path.write_text(ini)
    # HOME: don't read ~/.irc3/passwd.ini
    with (
        patch.dict(os.environ, {"HOME": str(tmp_path), **env}),
        patch("onebot.OneBot.from_config") as from_config,
    ):
        run([str(path)])
    return from_config.call_args.args[0]


@pytest.mark.parametrize("key", ["password", "sasl_password"])
def test_bot_section(tmp_path, key):
    cfg = load_config(
        tmp_path, "[bot]\nnick = bot\n", {f"IRC3__BOT__{key.upper()}": "from-env"}
    )
    assert cfg[key] == "from-env"
    assert cfg["nick"] == "bot"


@pytest.mark.parametrize(
    ("plugin", "key"),
    [
        ("hass", "api_key"),
        ("lastfm", "api_key"),
        ("lastfm", "api_secret"),
        ("rdw_kenteken", "rdw_app_token"),
        ("spotify", "client_id"),
        ("spotify", "client_secret"),
        ("trakt", "client_id"),
        ("urlinfo", "youtube_api_key"),
        ("urlinfo", "reddit_client_id"),
        ("urlinfo", "reddit_client_secret"),
        ("wolframalpha", "appid"),
    ],
)
def test_plugin_section(tmp_path, plugin, key):
    cfg = load_config(
        tmp_path,
        f"[bot]\nnick = bot\n[onebot.plugins.{plugin}]\n",
        {f"IRC3__ONEBOT__PLUGINS__{plugin.upper()}__{key.upper()}": "from-env"},
    )
    assert cfg[f"onebot.plugins.{plugin}"][key] == "from-env"


def test_environment_overrides_file(tmp_path):
    cfg = load_config(
        tmp_path,
        "[bot]\n[onebot.plugins.lastfm]\napi_key = file\napi_secret = file\n",
        {"IRC3__ONEBOT__PLUGINS__LASTFM__API_KEY": "p$a${s}%s"},
    )
    assert cfg["onebot.plugins.lastfm"]["api_key"] == "p$a${s}%s"
    assert cfg["onebot.plugins.lastfm"]["api_secret"] == "file"


def test_mediawiki_password(tmp_path):
    section = "onebot.plugins.urlinfo.mediawiki_sites.wiki.example.com"
    cfg = load_config(
        tmp_path,
        f"[bot]\n[{section}]\nusername = BotUser\n",
        {
            "IRC3__ONEBOT__PLUGINS__URLINFO__MEDIAWIKI_SITES"
            "__WIKI__EXAMPLE__COM__PASSWORD": "from-env"
        },
    )
    assert cfg[section]["username"] == "BotUser"
    assert cfg[section]["password"] == "from-env"


def test_nickserv_command(tmp_path):
    """A list needs a newline, also if it has only one item"""
    command = "PRIVMSG NickServ :IDENTIFY hunter2"
    cfg = load_config(
        tmp_path,
        "[bot]\n[onebot.plugins.execute]\n",
        {"IRC3__ONEBOT__PLUGINS__EXECUTE__COMMANDS": f"\n{command}"},
    )
    assert cfg["onebot.plugins.execute"]["commands"] == [command]
