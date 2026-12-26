import unittest
from datetime import date, timedelta
from typing import ClassVar
from unittest.mock import MagicMock, patch

import requests

from onebot.plugins.rdw_kenteken import (
    format_date,
    format_drivetrain,
    format_flags,
    format_price,
    format_summary,
    format_title,
    normalize_plate,
)
from onebot.testing import BotTestCase


class NormalizePlateTest(unittest.TestCase):
    def test_strips_dashes(self):
        assert normalize_plate("N-524-KT") == "N524KT"

    def test_strips_spaces(self):
        assert normalize_plate("N 524 KT") == "N524KT"

    def test_uppercases(self):
        assert normalize_plate("n524kt") == "N524KT"

    def test_already_normalized(self):
        assert normalize_plate("N524KT") == "N524KT"


class FormatDateTest(unittest.TestCase):
    def test_formats_date(self):
        assert format_date("20270806") == "06-08-2027"


class FormatPriceTest(unittest.TestCase):
    def test_thousands_separator(self):
        assert format_price("27645") == "€27.645"

    def test_large_price(self):
        assert format_price("127645") == "€127.645"

    def test_small_price(self):
        assert format_price("999") == "€999"


class FormatDrivetrainTest(unittest.TestCase):
    PETROL: ClassVar[dict] = {
        "brandstof_volgnummer": "2",
        "brandstof_omschrijving": "Benzine",
        "nettomaximumvermogen": "112.00",
        "uitlaatemissieniveau": "EURO 6 EA",
    }
    ELECTRIC: ClassVar[dict] = {
        "brandstof_volgnummer": "1",
        "brandstof_omschrijving": "Elektriciteit",
        "nominaal_continu_maximumvermogen": "58.00",
        "netto_max_vermogen_elektrisch": "83.00",
        "uitlaatemissieniveau": "EURO 6",
    }

    def test_with_full_fuel_record(self):
        result = format_drivetrain({"cilinderinhoud": "998"}, [FUEL_RECORD])
        assert result == "Benzine 1.0L 88kW EURO 6 AP"

    def test_without_fuel(self):
        assert format_drivetrain({"cilinderinhoud": "1598"}, []) == "1.6L"

    def test_rounds_power(self):
        fuel = {"brandstof_omschrijving": "Diesel", "nettomaximumvermogen": "110.50"}
        assert format_drivetrain({"cilinderinhoud": "1995"}, [fuel]) == (
            "Diesel 2.0L 111kW"
        )

    def test_electric_uses_peak_power(self):
        fuel = {**self.ELECTRIC, "uitlaatemissieniveau": "AX"}
        assert format_drivetrain({}, [fuel]) == "Elektriciteit 83kW AX"

    def test_hybrid_shows_both_fuels_in_rdw_order(self):
        expected = "Elektriciteit 83kW + Benzine 1.8L 112kW EURO 6 EA"
        vehicle = {"cilinderinhoud": "1798"}
        for fuels in ([self.ELECTRIC, self.PETROL], [self.PETROL, self.ELECTRIC]):
            assert format_drivetrain(vehicle, fuels) == expected

    def test_two_burning_fuels_show_engine_size_once(self):
        lpg = {"brandstof_volgnummer": "1", "brandstof_omschrijving": "LPG"}
        result = format_drivetrain({"cilinderinhoud": "1598"}, [lpg, self.PETROL])
        assert result == "LPG 1.6L + Benzine 112kW EURO 6 EA"


class FormatTitleTest(unittest.TestCase):
    def test_make_is_not_repeated(self):
        v = {"merk": "BMW", "handelsbenaming": "BMW 2002FL", "inrichting": "sedan"}
        assert format_title(v) == "BMW 2002FL Sedan"
        assert format_title({**v, "handelsbenaming": "BMW"}) == "BMW Sedan"

    def test_make_kept_when_model_only_shares_letters(self):
        v = {"merk": "MAN", "handelsbenaming": "MANTRA", "inrichting": "bus"}
        assert format_title(v) == "MAN MANTRA Bus"

    def test_placeholders_are_hidden(self):
        for text in ("N.v.t.", "N/A", "NVT", "-", "ONBEKEND", "Niet geregistreerd"):
            with self.subTest(text=text):
                v = {"merk": "KIA", "handelsbenaming": text, "inrichting": text}
                assert format_title(v) == "KIA"

    def test_mpv_stays_uppercase(self):
        v = {"merk": "KIA", "handelsbenaming": "CARENS", "inrichting": "MPV"}
        assert format_title(v) == "KIA CARENS MPV"


VEHICLE_RECORD = {
    "kenteken": "N524KT",
    "merk": "KIA",
    "handelsbenaming": "CEED",
    "inrichting": "stationwagen",
    "datum_eerste_toelating": "20211115",
    "datum_eerste_tenaamstelling_in_nederland": "20211115",
    "catalogusprijs": "27645",
    "vervaldatum_apk": "20990806",
    "cilinderinhoud": "998",
    "maximale_constructiesnelheid": "190",
    "export_indicator": "Nee",
    "openstaande_terugroepactie_indicator": "Nee",
    "tellerstandoordeel": "Logisch",
    "wacht_op_keuren": "Geen verstrekking in Open Data",
}

FUEL_RECORD = {
    "kenteken": "N524KT",
    "brandstof_omschrijving": "Benzine",
    "nettomaximumvermogen": "88.30",
    "uitlaatemissieniveau": "EURO 6 AP",
}


def _mock_response(data):
    mock = MagicMock()
    mock.json.return_value = data
    mock.raise_for_status.return_value = None
    return mock


class RdwCommandTestCase(BotTestCase):
    config: ClassVar[dict] = {
        "includes": ["onebot.plugins.rdw_kenteken", "irc3.plugins.command"],
        "cmd": "!",
        "onebot.plugins.rdw_kenteken": {"rdw_app_token": "test-token"},
    }

    def setUp(self):
        super().setUp()
        self.callFTU()

    @patch("onebot.plugins.rdw_kenteken.requests.get")
    def test_happy_path(self, mock_get):
        mock_get.side_effect = [
            _mock_response([VEHICLE_RECORD]),
            _mock_response([FUEL_RECORD]),
        ]
        self.bot.dispatch(":user!user@host PRIVMSG #chan :!rdw N-524-KT")
        self.assertSent(
            [
                "PRIVMSG #chan :N524KT: KIA CEED Stationwagen | 2021 | Benzine 1.0L 88kW EURO 6 AP | Catalogus: €27.645 | APK: 06-08-2099 | Top: 190 km/h"
            ]
        )

    @patch("onebot.plugins.rdw_kenteken.requests.get")
    def test_plate_not_found(self, mock_get):
        mock_get.return_value = _mock_response([])
        self.bot.dispatch(":user!user@host PRIVMSG #chan :!rdw XXXXXX")
        self.assertSent(["PRIVMSG #chan :Kenteken niet gevonden."])

    @patch("onebot.plugins.rdw_kenteken.requests.get")
    def test_http_error(self, mock_get):
        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_get.return_value.raise_for_status.side_effect = (
            requests.exceptions.HTTPError(response=mock_response)
        )
        self.bot.dispatch(":user!user@host PRIVMSG #chan :!rdw N524KT")
        self.assertSent(["PRIVMSG #chan :Fout bij opvragen RDW data (HTTP 500)."])

    @patch("onebot.plugins.rdw_kenteken.requests.get")
    def test_timeout(self, mock_get):
        mock_get.side_effect = requests.exceptions.Timeout()
        self.bot.dispatch(":user!user@host PRIVMSG #chan :!rdw N524KT")
        self.assertSent(["PRIVMSG #chan :RDW verzoek verlopen."])

    @patch("onebot.plugins.rdw_kenteken.requests.get")
    def test_request_exception(self, mock_get):
        mock_get.side_effect = requests.exceptions.ConnectionError()
        self.bot.dispatch(":user!user@host PRIVMSG #chan :!rdw N524KT")
        self.assertSent(["PRIVMSG #chan :RDW verzoek mislukt."])

    @patch("onebot.plugins.rdw_kenteken.requests.get")
    def test_flags_imported_sends_second_message(self, mock_get):
        imported_vehicle = {
            **VEHICLE_RECORD,
            "datum_eerste_toelating": "20200101",
            "datum_eerste_tenaamstelling_in_nederland": "20211115",
        }
        mock_get.side_effect = [
            _mock_response([imported_vehicle]),
            _mock_response([FUEL_RECORD]),
        ]
        self.bot.dispatch(":user!user@host PRIVMSG #chan :!rdw N524KT")
        self.assertSent(
            [
                "PRIVMSG #chan :N524KT: KIA CEED Stationwagen | 2020 | Benzine 1.0L 88kW EURO 6 AP | Catalogus: €27.645 | APK: 06-08-2099 | Top: 190 km/h",
                "PRIVMSG #chan :⚠ N524KT: geïmporteerd",
            ]
        )

    @patch("onebot.plugins.rdw_kenteken.requests.get")
    def test_fuel_fetch_failure_still_returns_summary(self, mock_get):
        error_response = MagicMock()
        error_response.raise_for_status.side_effect = (
            requests.exceptions.ConnectionError()
        )
        mock_get.side_effect = [
            _mock_response([VEHICLE_RECORD]),
            error_response,
        ]
        self.bot.dispatch(":user!user@host PRIVMSG #chan :!rdw N524KT")
        self.assertSent(
            [
                "PRIVMSG #chan :N524KT: KIA CEED Stationwagen | 2021 | 1.0L | Catalogus: €27.645 | APK: 06-08-2099 | Top: 190 km/h"
            ]
        )

    @patch("onebot.plugins.rdw_kenteken.requests.get")
    def test_missing_price_still_returns_summary(self, mock_get):
        vehicle = {k: v for k, v in VEHICLE_RECORD.items() if k != "catalogusprijs"}
        mock_get.side_effect = [
            _mock_response([vehicle]),
            _mock_response([FUEL_RECORD]),
        ]
        self.bot.dispatch(":user!user@host PRIVMSG #chan :!rdw N524KT")
        self.assertSent(
            [
                "PRIVMSG #chan :N524KT: KIA CEED Stationwagen | 2021 | Benzine 1.0L 88kW EURO 6 AP | APK: 06-08-2099 | Top: 190 km/h"
            ]
        )


class FormatSummaryTest(unittest.TestCase):
    def test_each_optional_field_can_be_missing(self):
        full = format_summary("N524KT", VEHICLE_RECORD, [FUEL_RECORD])
        shown = {
            "handelsbenaming": "CEED ",
            "datum_eerste_toelating": " | 2021",
            "catalogusprijs": " | Catalogus: €27.645",
            "vervaldatum_apk": " | APK: 06-08-2099",
            "cilinderinhoud": " 1.0L",
            "maximale_constructiesnelheid": " | Top: 190 km/h",
            "brandstof_omschrijving": "Benzine ",
            "nettomaximumvermogen": " 88kW",
            "uitlaatemissieniveau": " EURO 6 AP",
        }
        for field, text in shown.items():
            with self.subTest(field=field):
                vehicle = {k: v for k, v in VEHICLE_RECORD.items() if k != field}
                fuel = {k: v for k, v in FUEL_RECORD.items() if k != field}
                assert text in full
                assert format_summary("N524KT", vehicle, [fuel]) == full.replace(
                    text, ""
                )

    def test_only_required_fields(self):
        vehicle = {"merk": "KIA", "inrichting": "stationwagen"}
        assert format_summary("N524KT", vehicle, []) == "N524KT: KIA Stationwagen"
        assert format_flags("N524KT", vehicle) is None


class FormatFlagsTest(unittest.TestCase):
    def test_no_flags_returns_none(self):
        assert format_flags("N524KT", VEHICLE_RECORD) is None

    def test_imported_when_nl_registration_much_later(self):
        v = {
            **VEHICLE_RECORD,
            "datum_eerste_toelating": "20200101",
            "datum_eerste_tenaamstelling_in_nederland": "20211115",
        }
        assert format_flags("N524KT", v) == "⚠ N524KT: geïmporteerd"

    def test_not_imported_when_same_day(self):
        assert format_flags("N524KT", VEHICLE_RECORD) is None

    def test_exported(self):
        v = {**VEHICLE_RECORD, "export_indicator": "Ja"}
        assert format_flags("N524KT", v) == "⚠ N524KT: geëxporteerd"

    def test_suspicious_mileage(self):
        v = {**VEHICLE_RECORD, "tellerstandoordeel": "Onlogisch"}
        result = format_flags("N524KT", v)
        assert (
            result
            == "⚠ N524KT: verdachte kilometerstand (tellerstandoordeel: Onlogisch)"
        )

    def test_unjudged_mileage_is_not_suspicious(self):
        for verdict in ("Geen oordeel", "Niet geregistreerd"):
            with self.subTest(verdict=verdict):
                v = {**VEHICLE_RECORD, "tellerstandoordeel": verdict}
                assert format_flags("N524KT", v) is None

    def test_expired_apk(self):
        today = date.today()
        cases = {
            today - timedelta(days=1): "⚠ N524KT: APK verlopen",
            today: None,
        }
        for apk, expected in cases.items():
            with self.subTest(apk=apk):
                v = {**VEHICLE_RECORD, "vervaldatum_apk": f"{apk:%Y%m%d}"}
                assert format_flags("N524KT", v) == expected

    def test_open_recall(self):
        v = {**VEHICLE_RECORD, "openstaande_terugroepactie_indicator": "Ja"}
        assert format_flags("N524KT", v) == "⚠ N524KT: openstaande terugroepactie"

    def test_pending_inspection(self):
        v = {**VEHICLE_RECORD, "wacht_op_keuren": "Wacht op keuren"}
        assert format_flags("N524KT", v) == "⚠ N524KT: wacht op keuren: Wacht op keuren"

    def test_multiple_flags_combined(self):
        v = {
            **VEHICLE_RECORD,
            "export_indicator": "Ja",
            "openstaande_terugroepactie_indicator": "Ja",
        }
        assert (
            format_flags("N524KT", v)
            == "⚠ N524KT: geëxporteerd, openstaande terugroepactie"
        )
