# SPDX-License-Identifier: MIT
"""The Control Center speaks the language chosen in Omarchy (~/.config/omarchy/language), not only LANG."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from oe.control_center import localization

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("msgfmt"), "gettext tools unavailable")
class OmarchyLanguageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        catalog = self.root / "locale/it/LC_MESSAGES/omarchy-enterprise.mo"
        catalog.parent.mkdir(parents=True)
        subprocess.run(["msgfmt", "--check", "-o", catalog, ROOT / "locale/it/LC_MESSAGES/omarchy-enterprise.po"], check=True)
        self.config = self.root / "config"

    def choose(self, code):
        (self.config / "omarchy").mkdir(parents=True, exist_ok=True)
        (self.config / "omarchy" / "language").write_text(code + "\n")

    def text(self, **env):
        with mock.patch.dict(os.environ, dict({"XDG_CONFIG_HOME": str(self.config), "LANGUAGE": "", "LANG": "en_US.UTF-8"}, **env)), \
                mock.patch.object(localization, "LOCALE", self.root / "locale"):
            return localization.translation().gettext("Overview")

    def test_omarchy_italian_wins_over_an_english_session(self):
        self.choose("it")
        self.assertEqual(self.text(), "Panoramica")

    def test_omarchy_english_wins_over_an_italian_session(self):
        self.choose("en")
        self.assertEqual(self.text(LANG="it_IT.UTF-8", LANGUAGE="it"), "Overview")

    def test_without_the_file_the_session_decides(self):
        self.assertEqual(self.text(LANG="it_IT.UTF-8"), "Panoramica")
        self.assertEqual(self.text(), "Overview")

    def test_invalid_file_is_ignored_and_gtk_follows(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.config)}):
            self.choose("../../etc")
            self.assertIsNone(localization.omarchy_language())
            self.choose("pt-BR")
            self.assertEqual(localization.session_languages(), ["pt_BR", "pt"])
            environ = {}
            localization.follow_omarchy_language(environ)
            self.assertEqual(environ["LANGUAGE"], "pt_BR:pt")
            environ = {"LANGUAGE": "de"}
            localization.follow_omarchy_language(environ)
            self.assertEqual(environ["LANGUAGE"], "de")


if __name__ == "__main__":
    unittest.main()
