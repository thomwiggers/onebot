import logging
import re
from datetime import date
from typing import ClassVar, Self

import irc3
import requests
from irc3.plugins.command import command

logger = logging.getLogger(__name__)

RDW_BASE = "https://opendata.rdw.nl/resource/"
VEHICLE_DATASET = "m9d7-ebf2"
FUEL_DATASET = "8ys7-d773"

# RDW leaves a field out of the JSON when it has no value for the vehicle.
# Counted over both datasets on 2026-12-26 (16.9M vehicles, 17.1M fuel records):
#   always present: merk, inrichting, and the fields with a placeholder such as
#     "Niet geregistreerd" (export_indicator, tellerstandoordeel,
#     openstaande_terugroepactie_indicator, wacht_op_keuren)
#   sometimes missing: every other field used here. For example, only 61% of the
#     vehicles have a catalogusprijs and 73% a vervaldatum_apk.

# What RDW fills in when it has no real model name or body type
PLACEHOLDERS = {"-", "n/a", "n.v.t.", "niet geregistreerd", "nvt", "onbekend"}


def normalize_plate(plate: str) -> str:
    """Strip dashes/spaces and uppercase a license plate.

    >>> normalize_plate("N-524-KT")
    'N524KT'
    >>> normalize_plate("n 524 kt")
    'N524KT'
    """
    return re.sub(r"[\s-]", "", plate).upper()


def format_date(yyyymmdd: str) -> str:
    """Reformat YYYYMMDD to DD-MM-YYYY.

    >>> format_date("20270806")
    '06-08-2027'
    """
    return f"{yyyymmdd[6:8]}-{yyyymmdd[4:6]}-{yyyymmdd[0:4]}"


def format_price(price_str: str) -> str:
    """Format price with Dutch thousands separator and euro sign.

    >>> format_price("27645")
    '€27.645'
    """
    return "€" + f"{int(price_str):,}".replace(",", ".")


def format_power(fuel: dict) -> str | None:
    """Format the power, which RDW stores in other fields for electric motors.

    >>> format_power({"nettomaximumvermogen": "88.30"})
    '88kW'
    >>> format_power({"netto_max_vermogen_elektrisch": "208.00", "nominaal_continu_maximumvermogen": "88.00"})
    '208kW'

    Older electric cars only have the continuous power, which is well below the peak.

    >>> format_power({"nominaal_continu_maximumvermogen": "43.00"})
    '43kW continu'
    """
    if power := (
        fuel.get("nettomaximumvermogen") or fuel.get("netto_max_vermogen_elektrisch")
    ):
        return _format_kw(power)
    if power := fuel.get("nominaal_continu_maximumvermogen"):
        return f"{_format_kw(power)} continu"
    return None


def _format_kw(power: str) -> str:
    return f"{int(float(power) + 0.5)}kW"


def format_drivetrain(vehicle: dict, fuels: list[dict]) -> str:
    """Format drivetrain: fuel type, engine size, power, emission level.

    >>> format_drivetrain({"cilinderinhoud": "998"}, [{"brandstof_omschrijving": "Benzine", "nettomaximumvermogen": "88.30", "uitlaatemissieniveau": "EURO 6 AP"}])
    'Benzine 1.0L 88kW EURO 6 AP'
    >>> format_drivetrain({"cilinderinhoud": "998"}, [])
    '1.0L'

    Hybrids and LPG cars have a record for each fuel:

    >>> format_drivetrain({"cilinderinhoud": "1798"}, [{"brandstof_omschrijving": "Elektriciteit"}, {"brandstof_omschrijving": "Benzine"}])
    'Elektriciteit + Benzine 1.8L'
    """
    fuels = sorted(fuels, key=lambda fuel: int(fuel.get("brandstof_volgnummer", 0)))
    engine_size = ""
    if vehicle.get("cilinderinhoud"):
        engine_size = f"{int(vehicle['cilinderinhoud']) / 1000:.1f}L"

    # The engine size and emission level belong to the first fuel that burns
    engine = next((fuel for fuel in fuels if not _is_electric(fuel)), None)
    sources = []
    for fuel in fuels:
        parts = [
            fuel.get("brandstof_omschrijving"),
            engine_size if fuel is engine else None,
            format_power(fuel),
        ]
        if source := " ".join(part for part in parts if part):
            sources.append(source)
    drivetrain = " + ".join(sources)
    if engine is None:
        drivetrain = f"{drivetrain} {engine_size}".strip()

    by_relevance = sorted(fuels, key=_is_electric)
    emissions = [fuel.get("uitlaatemissieniveau") for fuel in by_relevance]
    emission = next((level for level in emissions if level), "")
    return f"{drivetrain} {emission}".strip()


def _is_electric(fuel: dict) -> bool:
    return fuel.get("brandstof_omschrijving") == "Elektriciteit"


def format_title(vehicle: dict) -> str:
    """Format the make, model and body type.

    >>> format_title({"merk": "BMW", "handelsbenaming": "BMW 2002FL", "inrichting": "sedan"})
    'BMW 2002FL Sedan'
    >>> format_title({"merk": "KRONE", "handelsbenaming": "N/A", "inrichting": "Niet geregistreerd"})
    'KRONE'
    """
    make = vehicle["merk"]
    model = vehicle.get("handelsbenaming", "")
    body = vehicle["inrichting"]
    if model.casefold() in PLACEHOLDERS:
        model = ""
    if body.casefold() in PLACEHOLDERS:
        body = ""
    # Many model names already start with the make
    if re.match(rf"{re.escape(make)}(?!\w)", model, re.IGNORECASE):
        make = ""
    # Not capitalize(), which would turn MPV into Mpv
    body = body[:1].upper() + body[1:]
    return " ".join(part for part in (make, model, body) if part)


def format_summary(plate: str, vehicle: dict, fuels: list[dict]) -> str:
    """Format a one-line vehicle summary for IRC.

    Leaves out what RDW has no value for; only merk and inrichting are always there.

    >>> format_summary("N524KT", {"merk": "KIA", "inrichting": "stationwagen"}, [])
    'N524KT: KIA Stationwagen'
    """
    parts = [f"{plate}: {format_title(vehicle)}"]
    if first_registration := vehicle.get("datum_eerste_toelating"):
        parts.append(first_registration[:4])
    if drivetrain := format_drivetrain(vehicle, fuels):
        parts.append(drivetrain)
    if price := vehicle.get("catalogusprijs"):
        parts.append(f"Catalogus: {format_price(price)}")
    if apk := vehicle.get("vervaldatum_apk"):
        parts.append(f"APK: {format_date(apk)}")
    if speed := vehicle.get("maximale_constructiesnelheid"):
        parts.append(f"Top: {speed} km/h")
    return " | ".join(parts)


def format_flags(plate: str, vehicle: dict) -> str | None:
    """Return a warning line if suspicious conditions apply, else None."""
    flags = []

    first_toelating = vehicle.get("datum_eerste_toelating", "")
    first_nl = vehicle.get("datum_eerste_tenaamstelling_in_nederland", "")
    if first_toelating and first_nl:
        dt_toelating = date(
            int(first_toelating[:4]),
            int(first_toelating[4:6]),
            int(first_toelating[6:8]),
        )
        dt_nl = date(
            int(first_nl[:4]),
            int(first_nl[4:6]),
            int(first_nl[6:8]),
        )
        if (dt_nl - dt_toelating).days > 30:
            flags.append("geïmporteerd")

    if vehicle.get("export_indicator") == "Ja":
        flags.append("geëxporteerd")

    # YYYYMMDD sorts by date. The APK is still valid on the day itself.
    apk = vehicle.get("vervaldatum_apk")
    if apk and apk < f"{date.today():%Y%m%d}":
        flags.append("APK verlopen")

    # The other values, "Geen oordeel" and "Niet geregistreerd", mean that RDW
    # didn't judge the mileage, which says nothing bad about the vehicle.
    if vehicle.get("tellerstandoordeel") == "Onlogisch":
        flags.append("verdachte kilometerstand (tellerstandoordeel: Onlogisch)")

    if vehicle.get("openstaande_terugroepactie_indicator") == "Ja":
        flags.append("openstaande terugroepactie")

    wacht = vehicle.get("wacht_op_keuren", "Geen verstrekking in Open Data")
    if wacht and wacht != "Geen verstrekking in Open Data":
        flags.append(f"wacht op keuren: {wacht}")

    if not flags:
        return None

    return f"⚠ {plate}: {', '.join(flags)}"


def _rdw_get(url: str, params: dict, app_token: str) -> list:
    headers = {"X-App-Token": app_token}
    response = requests.get(url, params=params, headers=headers, timeout=10)
    response.raise_for_status()
    return response.json()


@irc3.plugin
class RdwKentekenPlugin:
    """Plugin for looking up Dutch vehicle registration data."""

    requires: ClassVar[list[str]] = ["irc3.plugins.command"]

    def __init__(self, bot):
        self.bot = bot
        self.log = bot.log.getChild(__name__)
        self.config = bot.config.get(__name__, {})
        self.app_token = self.config["rdw_app_token"]

    @command
    def rdw(self, mask, target, args):
        """Look up vehicle info by Dutch license plate.

        %%rdw <plate>
        """
        plate = normalize_plate(args["<plate>"])

        try:
            vehicles = _rdw_get(
                f"{RDW_BASE}{VEHICLE_DATASET}.json",
                {"kenteken": plate},
                self.app_token,
            )
        except requests.exceptions.Timeout:
            self.bot.privmsg(target, "RDW verzoek verlopen.")
            return
        except requests.exceptions.HTTPError as e:
            code = e.response.status_code if e.response is not None else "?"
            self.bot.privmsg(target, f"Fout bij opvragen RDW data (HTTP {code}).")
            return
        except requests.exceptions.RequestException:
            self.log.exception("RDW request failed for plate %s", plate)
            self.bot.privmsg(target, "RDW verzoek mislukt.")
            return

        if not vehicles:
            self.bot.privmsg(target, "Kenteken niet gevonden.")
            return

        vehicle = vehicles[0]

        try:
            fuels = _rdw_get(
                f"{RDW_BASE}{FUEL_DATASET}.json",
                {"kenteken": plate},
                self.app_token,
            )
        except requests.exceptions.RequestException:
            self.log.warning("Could not fetch fuel data for %s", plate)
            fuels = []

        self.bot.privmsg(target, format_summary(plate, vehicle, fuels))
        flags = format_flags(plate, vehicle)
        if flags:
            self.bot.privmsg(target, flags)

    @classmethod
    def reload(cls, old: Self) -> Self:  # pragma: no cover
        return cls(old.bot)
