"""
test_plugin_hass
----------------

Tests for the Home Assistant plugin
"""

import json
from typing import ClassVar
from unittest.mock import patch

import requests

from onebot.testing import BotTestCase

STATE = {
    "state": "1234",
    "attributes": {"friendly_name": "PV yield", "unit_of_measurement": "W"},
}


def make_response(status_code=200, text=""):
    response = requests.Response()
    response.status_code = status_code
    response.encoding = "utf-8"
    response._content = text.encode()
    return response


class HassPluginTestCase(BotTestCase):
    config: ClassVar[dict] = {
        "includes": ["onebot.plugins.hass"],
        "onebot.plugins.hass": {
            "api_key": "secret",
            "hass_host": "https://hass.example.com",
            "solar_sensor": "inverter_power",
            "sensors": ["temperature", "humidity"],
        },
        "irc3.plugins.command": {"antiflood": False},
        "cmd": "!",
    }

    def setUp(self):
        super().setUp()
        self.callFTU()

    def send(self, command, **kwargs):
        with patch("requests.get", **kwargs) as get:
            self.bot.dispatch(f":bar!foo@host PRIVMSG #chan :{command}")
        return get

    def test_solar(self):
        get = self.send("!solar", return_value=make_response(text=json.dumps(STATE)))

        self.assertSent(["PRIVMSG #chan :PV yield: 1234 W"])
        self.assertEqual(
            get.call_args.args,
            ("https://hass.example.com/api/states/sensor.inverter_power",),
        )
        self.assertEqual(
            get.call_args.kwargs["headers"]["Authorization"], "Bearer secret"
        )
        self.assertIsNotNone(get.call_args.kwargs.get("timeout"))

    def test_sensor(self):
        get = self.send(
            "!sensor temperature", return_value=make_response(text=json.dumps(STATE))
        )

        self.assertSent(["PRIVMSG #chan :PV yield: 1234 W"])
        self.assertTrue(get.call_args.args[0].endswith("/sensor.temperature"))

    def test_sensor_that_is_not_allowed(self):
        get = self.send("!sensor front_door")

        self.assertSent(["PRIVMSG #chan :Invalid sensor"])
        get.assert_not_called()

    def test_no_sensors_configured(self):
        self.callFTU(**{"onebot.plugins.hass": {}})
        get = self.send("!sensor temperature")

        self.assertSent(["PRIVMSG #chan :Invalid sensor"])
        get.assert_not_called()

    def test_no_solar_sensor_configured(self):
        self.callFTU(**{"onebot.plugins.hass": {}})
        get = self.send("!solar")

        self.assertSent(["PRIVMSG #chan :No solar sensor configured"])
        get.assert_not_called()

    def test_http_error(self):
        self.send("!solar", return_value=make_response(500))
        self.assertSent(["PRIVMSG #chan :Invalid response from Home Assistant"])

    def test_invalid_json(self):
        self.send("!solar", return_value=make_response(text="<html>"))
        self.assertSent(["PRIVMSG #chan :Invalid JSON from Home Assistant"])

    def test_unexpected_json(self):
        self.send("!solar", return_value=make_response(text="{}"))
        self.assertSent(["PRIVMSG #chan :JSON not as expected from Home Assistant"])

    def test_unreachable(self):
        self.send("!solar", side_effect=requests.ConnectionError)
        self.assertSent(["PRIVMSG #chan :Could not reach Home Assistant"])
