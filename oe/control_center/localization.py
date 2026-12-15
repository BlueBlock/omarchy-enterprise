# SPDX-License-Identifier: MIT
"""Session-local translations with an English fallback.

The language is the one chosen in Omarchy (Setup > Region > Language, `omarchy-language`), kept per user in
~/.config/omarchy/language; without that file, the session's LANGUAGE/LANG decide. LANG itself is set by Omarchy
only for apps started after the next sign-in (uwsm env.d), so the language file is read directly."""
import gettext
import os
import re
from pathlib import Path

LOCALE = Path(__file__).resolve().parents[2] / "locale"
if not LOCALE.is_dir():
    LOCALE = Path(__file__).resolve().parents[4] / "share/locale"
CODE = re.compile(r"[a-z]{2,3}(?:-[A-Z]{2}|-[A-Za-z]{4})?")


def omarchy_language():
    """The Omarchy language code of this user (for example "it" or "pt-BR"), or None."""
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    try:
        code = (base / "omarchy" / "language").read_text(encoding="utf-8").split("\n", 1)[0].strip()
    except (OSError, UnicodeDecodeError):
        return None
    return code if CODE.fullmatch(code) else None


def session_languages():
    """gettext languages from the Omarchy choice ("pt-BR" → pt_BR, then pt), or None to use the environment."""
    code = omarchy_language()
    if not code:
        return None
    full = code.replace("-", "_")
    return [full] if "_" not in full else [full, full.split("_")[0]]


def translation(languages=None):
    return gettext.translation("omarchy-enterprise", localedir=LOCALE,
                               languages=languages if languages is not None else session_languages(), fallback=True)


def follow_omarchy_language(environ=os.environ):
    """GTK's own words (Cancel, Open…) follow LANGUAGE too: set it from the Omarchy choice when the session has none."""
    languages = session_languages()
    if languages and not environ.get("LANGUAGE"):
        environ["LANGUAGE"] = ":".join(languages)


follow_omarchy_language()
_ = translation().gettext
