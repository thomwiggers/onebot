"""
================================================
:mod:`onebot.plugins.hass` Home Assistant
================================================

This plugin shows the state of Home Assistant sensors

Leave off the ``sensor.`` prefix in sensor names:

.. code-block:: ini

    [onebot.plugins.hass]
    hass_host = https://homeassistant.example.com
    api_key = my-long-lived-access-token
    # Shown by the solar command
    solar_sensor = inverter_power
    # Sensors that the sensor command may show
    sensors =
        living_room_temperature
        living_room_humidity
"""

from json import JSONDecodeError
from typing import ClassVar

import requests
from irc3 import plugin
from irc3.plugins.command import command


@plugin
class HassPlugin:
    """HomeAssistant Plugin"""

    requires: ClassVar[list[str]] = [
        "irc3.plugins.command",
    ]

    def __init__(self, bot):
        self.bot = bot
        self.log = bot.log.getChild(__name__)
        self.config = bot.config.get(__name__, {})
        self.api_key = self.config.get("api_key")
        self.hass_host = self.config.get("hass_host")
        self.solar_sensor = self.config.get("solar_sensor")
        self.allowed_sensors = self.config.get("sensors", [])

    @command
    def solar(self, _mask, _target, _args):
        """Get the current yield of Thom's solar panels

        %%solar
        """
        if not self.solar_sensor:
            return "No solar sensor configured"
        return self.get_sensor(self.solar_sensor)

    @command
    def sensor(self, _mask, _target, args) -> str:
        """Get the current value of a HASS sensor in Thom's home.

        Specify sensor_name without `sensor.`.

        %%sensor <sensor_name>
        """
        sensor_name = args["<sensor_name>"]
        if sensor_name not in self.allowed_sensors:
            return "Invalid sensor"
        return self.get_sensor(sensor_name)

    def get_sensor(self, sensor_name: str) -> str:
        url = f"{self.hass_host}/api/states/sensor.{sensor_name}"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "content-type": "application/json",
        }
        try:
            rsp = requests.get(url, headers=headers, timeout=10)
        except requests.RequestException:
            self.log.exception("Could not reach HA")
            return "Could not reach Home Assistant"
        if not rsp.ok:
            self.log.error(
                "Invalid response from HA: code %d: '%r'", rsp.status_code, rsp.text
            )
            return "Invalid response from Home Assistant"

        try:
            data = rsp.json()
            self.log.debug("JSON from HA: %r", data)
        except JSONDecodeError:
            self.log.exception("Got invalid response from HA: %r", rsp.text)
            return "Invalid JSON from Home Assistant"

        try:
            state = data["state"]
            friendly_name = data["attributes"]["friendly_name"]
            unit = data["attributes"]["unit_of_measurement"]
        except KeyError:
            self.log.exception("Got weird response from HA: %r", rsp.text)
            return "JSON not as expected from Home Assistant"

        return f"{friendly_name}: {state} {unit}"
