"""
test_plugin_python
------------------

Tests for the Python sandbox plugin
"""

from typing import ClassVar
from unittest.mock import MagicMock, patch

import requests

from onebot.testing import BotTestCase


class PythonPluginTestCase(BotTestCase):
    config: ClassVar[dict] = {
        "includes": ["onebot.plugins.python", "irc3.plugins.command"],
        "irc3.plugins.command": {"antiflood": False},
        "cmd": "!",
    }

    def setUp(self):
        super().setUp()
        with patch.dict("os.environ", {"PYTHON_SANDBOX_URL": "http://sandbox:1234"}):
            self.callFTU()

    def run_py(self, code="print(1)", stdout="", stderr=""):
        response = MagicMock()
        response.json.return_value = {"stdout": stdout, "stderr": stderr}
        with patch("requests.post", return_value=response) as post:
            self.bot.dispatch(f":bar!foo@host PRIVMSG #chan :!py {code}")
        return post

    def test_sends_code_to_the_sandbox(self):
        # not split like a shell would, so quotes have to survive
        post = self.run_py("print('a b')", stdout="a b")

        post.assert_called_once_with(
            "http://sandbox:1234", json={"code": "print('a b')"}, timeout=10
        )
        self.assertSent(["PRIVMSG #chan :a b"])

    def test_two_lines(self):
        self.run_py(stdout="1\n2")
        self.assertSent(["PRIVMSG #chan :1", "PRIVMSG #chan :2"])

    def test_too_many_lines(self):
        self.run_py(stdout="1\n2\n3")
        self.assertSent(["PRIVMSG #chan :Too many lines returned?"])

    def test_long_line_is_cut(self):
        self.run_py(stdout="a" * 201)
        self.assertSent([f"PRIVMSG #chan :{'a' * 200}"])

    def test_no_output(self):
        self.run_py()
        self.assertSent(["PRIVMSG #chan :No output."])

    def test_error(self):
        self.run_py(stdout="ignored", stderr="division by zero")
        self.assertSent(["PRIVMSG #chan :Error: division by zero"])

    def test_too_many_error_lines(self):
        self.run_py(stderr="1\n2\n3")
        self.assertSent(
            ["PRIVMSG #chan :Error: 1", "PRIVMSG #chan :Too many error lines returned?"]
        )

    def test_sandbox_unreachable(self):
        with patch("requests.post", side_effect=requests.ConnectionError):
            self.bot.dispatch(":bar!foo@host PRIVMSG #chan :!py 1")
        self.assertSent(["PRIVMSG #chan :Error: Could not connect to Python sandbox."])

    def test_sandbox_http_error(self):
        response = requests.Response()
        response.status_code = 500
        with patch("requests.post", return_value=response):
            self.bot.dispatch(":bar!foo@host PRIVMSG #chan :!py 1")
        self.assertSent(["PRIVMSG #chan :Error: Could not connect to Python sandbox."])
