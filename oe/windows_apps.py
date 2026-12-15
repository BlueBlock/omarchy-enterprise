# SPDX-License-Identifier: MIT
"""Windows apps as Omarchy apps: programs installed in the Windows VM of this PC (for example Office) open as
their own windows on Omarchy (RemoteApp); the Windows desktop is never shown. Programs that work with Wine can
instead run on Omarchy itself, each in its own Wine prefix (wine_apps): the engine of each app (Wine, VM or
automatic) is chosen per app or by Group Policy. The VM starts by itself in the background through the Windows launcher
(omarchy-enterprise-windows --app), with the same account and keyring password as the Windows icon.
RemoteApp must be allowed in the VM once (VM_REGISTRY, run as administrator in Windows 10/11 Pro/Enterprise).

Each app gets a menu entry (~/.local/share/applications/omarchy-enterprise-winapp-<id>.desktop) that runs
`omarchy-enterprise winapp run <id>`. Everything is per user; nothing needs root.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path, PureWindowsPath

ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
WINDOWS_PATH = re.compile(r"[A-Za-z]:\\(?!.*\.\.)[^\x00-\x1f\"<>|*?]{1,250}\.[Ee][Xx][Ee]")
MAX_NAME = 60
ENGINES = ("auto", "wine", "vm")
VM_LAUNCHER = "/usr/bin/omarchy-enterprise-windows"
VM_CONF = "/etc/omarchy-enterprise/windows-vm.conf"
OFFICE = "C:\\Program Files\\Microsoft Office\\root\\Office16\\"
# Ready-made programs for the VM (standard install paths; any other path can be typed)
VM_PRESETS = (
    ("Word", OFFICE + "WINWORD.EXE"), ("Excel", OFFICE + "EXCEL.EXE"), ("PowerPoint", OFFICE + "POWERPNT.EXE"),
    ("Outlook", OFFICE + "OUTLOOK.EXE"), ("OneNote", OFFICE + "ONENOTE.EXE"), ("Access", OFFICE + "MSACCESS.EXE"),
    ("Publisher", OFFICE + "MSPUB.EXE"), ("Microsoft Edge", "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"),
    ("Explorer", "C:\\Windows\\explorer.exe"), ("Notepad", "C:\\Windows\\System32\\notepad.exe"),
    ("Command Prompt", "C:\\Windows\\System32\\cmd.exe"),
    ("PowerShell", "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"),
)
# Run once in the VM as administrator (Command Prompt, Windows 10/11 Pro or Enterprise): allow RemoteApp, and
# resynchronize the clock every minute (a VM resumed after a suspension keeps the time it was frozen at, and domain
# logons fail with a clock more than 5 minutes off).
VM_REGISTRY = (
    'reg add "HKLM\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Terminal Server\\TSAppAllowList" '
    '/v fDisabledAllowList /t REG_DWORD /d 1 /f\n'
    'reg add "HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows NT\\Terminal Services" '
    '/v fAllowUnlistedRemotePrograms /t REG_DWORD /d 1 /f\n'
    'schtasks /Create /TN "OmarchyEnterprise-TimeSync" /SC MINUTE /MO 1 /RU SYSTEM /TR "w32tm /resync /nowait" /F')
# File types a program opens (menu entries list them, so Omarchy offers the program in "Open with")
MIME_TYPES = {
    "winword": "application/msword;application/vnd.openxmlformats-officedocument.wordprocessingml.document;"
               "application/rtf;application/vnd.oasis.opendocument.text;",
    "excel": "application/vnd.ms-excel;application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;text/csv;"
             "application/vnd.oasis.opendocument.spreadsheet;",
    "powerpnt": "application/vnd.ms-powerpoint;application/vnd.openxmlformats-officedocument.presentationml.presentation;"
                "application/vnd.oasis.opendocument.presentation;",
    "msaccess": "application/vnd.ms-access;application/x-msaccess;",
    "mspub": "application/x-mspublisher;",
    "visio": "application/vnd.visio;application/vnd.ms-visio.drawing;",
    "outlook": "application/vnd.ms-outlook;",
    "notepad": "text/plain;", "notepad++": "text/plain;",
    "msedge": "application/pdf;text/html;", "acrord32": "application/pdf;", "acrobat": "application/pdf;",
    "sumatrapdf": "application/pdf;", "7zfm": "application/zip;application/x-7z-compressed;application/x-rar;",
    "winmerge": "text/plain;", "winmergeu": "text/plain;", "i_view64": "image/jpeg;image/png;image/gif;image/bmp;image/tiff;",
}


def data_home():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")


def config_path():
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "omarchy-enterprise" / "windows-apps.json"


def desktop_path(app_id):
    return data_home() / "applications" / f"omarchy-enterprise-winapp-{app_id}.desktop"


def icon_path(app_id):
    return data_home() / "icons" / f"omarchy-enterprise-winapp-{app_id}.png"


def queue_dir():
    """The private queue the launcher shares with the starter in the VM (\\\\tsclient\\oelaunch)."""
    return Path(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent") / "omarchy-enterprise-winapps" / "queue"


PNG = b"\x89PNG\r\n\x1a\n"
MAX_ICON = 64 * 1024


def check_icon(data):
    """Icon of a program as found in the VM: a PNG of at most 64 KiB (anything else is dropped)."""
    if isinstance(data, str):
        import base64
        import binascii
        try:
            data = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            return None
    return data if isinstance(data, bytes) and data.startswith(PNG) and len(data) <= MAX_ICON else None


def tools():
    return {"freerdp": shutil.which("xfreerdp3") is not None,
            "vm": os.access(VM_LAUNCHER, os.X_OK) and Path(VM_CONF).exists()}


def load():
    try:
        apps = json.loads(config_path().read_text(encoding="utf-8")).get("apps", [])
    except (OSError, ValueError, AttributeError):
        return []
    return [a for a in apps if isinstance(a, dict) and ID.fullmatch(str(a.get("id", ""))) and a.get("kind") in ("vm", "app")
            and WINDOWS_PATH.fullmatch(str(a.get("program", ""))) and a.get("engine", "auto") in ENGINES]


def save(apps):
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"apps": apps}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def find(app_id):
    for app in load():
        if app["id"] == app_id:
            return app
    raise ValueError(f"no Windows app with id {app_id}")


def check_name(name):
    name = (name or "").strip()
    if not name or len(name) > MAX_NAME or re.search(r"[\x00-\x1f]", name):
        raise ValueError("the name is required (at most 60 characters, one line)")
    return name


def new_id(name, taken):
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] or "app"
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}-{n}", n + 1
    return candidate


# Windows VM of this PC
def add_vm(name, program, icon=None):
    program = (program or "").strip()
    if not WINDOWS_PATH.fullmatch(program):
        raise ValueError("the program path is not valid (for example C:\\Program Files\\App\\app.exe)")
    name = check_name(name)
    app = {"id": new_id(name, {a["id"] for a in load()}), "kind": "vm", "name": name, "program": program}
    icon = check_icon(icon)
    if icon:
        path = icon_path(app["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(icon)
    return _add(app)


# Wine on this PC (see wine_apps)
def effective(app):
    """(engine, source, note) of an app: "wine" or "vm", chosen by "policy", "user" or "automatic"."""
    from . import wine_apps
    return wine_apps.engine(app, wine_apps.read_policy(), tools()["vm"])


def add_wine(profile_id, installer, name=None, program=None, *, log=None, whole_folder=False):
    """Installs a program with Wine in a prefix of its own and adds it to the menu (a few minutes).
    profile_id "portable": installer is a program that runs without installation (copied, with its folder if asked)."""
    from . import wine_apps
    if profile_id == wine_apps.PORTABLE:
        name = check_name(name or Path(installer).stem)
        app = {"id": new_id(name, {a["id"] for a in load()}), "kind": "app", "name": name, "engine": "wine"}
        try:
            app = wine_apps.install_portable(app, installer, whole_folder=whole_folder, log=log)
        except BaseException:
            wine_apps.remove_prefix(app["id"])
            raise
        return _add(app)
    p = wine_apps.profile(profile_id) if profile_id else None
    if profile_id and p is None:
        raise ValueError(f"no profile {profile_id}")
    name = check_name(name or (p or {}).get("name"))
    program = (program or "").strip()
    if program and not WINDOWS_PATH.fullmatch(program):
        raise ValueError("the program path is not valid (for example C:\\Program Files\\App\\app.exe)")
    app = {"id": new_id(name, {a["id"] for a in load()}), "kind": "app", "name": name,
           "engine": "auto" if p else "wine", "profile": profile_id or ""}
    if program:
        app["program"] = program
    try:
        app = wine_apps.install(app, installer, log=log)
    except BaseException:
        wine_apps.remove_prefix(app["id"])
        raise
    return _add(app)


def set_engine(app_id, chosen):
    """The engine chosen by the user for an app: auto, wine or vm (unless Group Policy decides)."""
    from . import wine_apps
    if chosen not in ENGINES:
        raise ValueError("the engine is auto, wine or vm")
    policy = wine_apps.read_policy()
    if policy and not policy["allow_user_choice"]:
        raise ValueError("the engine of Windows apps is set by Group Policy on this PC")
    app = dict(find(app_id), engine=chosen)
    if effective(app)[0] == "wine" and wine_apps.installed_program(app) is None:
        raise ValueError("install the app with Wine first (Add a Windows app → Wine)")
    return _add(app)


# Menu entries
def _add(app):
    apps = [a for a in load() if a["id"] != app["id"]] + [app]
    save(apps)
    write_desktop(app)
    return app


def write_desktop(app):
    path = desktop_path(app["id"])
    path.parent.mkdir(parents=True, exist_ok=True)

    wine = effective(app)[0] == "wine"
    # VM apps: the window watcher gives each app window the class oe-winapp-<id> (one connection for all apps)
    window_class = PureWindowsPath(app["program"]).name.lower() if wine else f"oe-winapp-{app['id']}"
    mime = MIME_TYPES.get(PureWindowsPath(app["program"]).stem.lower(), "")
    path.write_text("[Desktop Entry]\nType=Application\n"
                    f"Name={app['name']}\nComment=Windows app ({'Wine on this PC' if wine else 'Windows VM'})\n"
                    f"Exec=/usr/bin/omarchy-enterprise winapp run {app['id']} %f\n"
                    f"Icon={icon_path(app['id']) if icon_path(app['id']).is_file() else 'windows'}\n"
                    "Terminal=false\nCategories=Office;\n"
                    + (f"MimeType={mime}\n" if mime else "")
                    + f"StartupWMClass={window_class}\n"
                    f"X-Omarchy-Enterprise-WindowsApp={app['id']}\n",
                    encoding="utf-8")
    os.chmod(path, 0o644)  # the menu reads it; a restrictive umask must not hide the app
    return path


def remove(app_id):
    app = find(app_id)
    save([a for a in load() if a["id"] != app_id])
    desktop_path(app_id).unlink(missing_ok=True)
    icon_path(app_id).unlink(missing_ok=True)
    if app.get("kind") == "app":
        from . import wine_apps
        wine_apps.remove_prefix(app_id)
    return app


def check_file(file):
    """A file to open in a Windows app: an existing regular file (its real path)."""
    if file is None or file == "":
        return None
    path = Path(file).expanduser().resolve()
    if not path.is_file() or re.search(r"[\x00-\x1f]", str(path)):
        raise ValueError(f"not a file: {file}")
    return path


def run(app_id, file=None, *, popen=subprocess.Popen):
    """Opens an app, with a file if given (Wine: as Z:\\…; VM: through the home shared as \\\\tsclient\\home)."""
    app = find(app_id)
    write_desktop(app)  # entries written before 1.2.1-5 had no file argument and one window class for all VM apps
    file = check_file(file)
    if effective(app)[0] == "wine":
        from . import wine_apps
        return wine_apps.start(app, file, popen=popen)
    if not tools()["vm"]:
        raise RuntimeError("the Windows VM launcher is not configured")
    if file is not None and not str(file).startswith(str(Path.home().resolve()) + "/"):
        raise ValueError("only files in your home folder can be opened in apps of the Windows VM")
    return popen([VM_LAUNCHER, "--app", app["program"], app["name"], app_id] + ([str(file)] if file else []),
                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def scan(*, popen=subprocess.Popen, timeout=420, poll=0.5):
    """Programs of the VM's Start menu: [{"name", "program", "icon"}] (icon: PNG bytes or None).

    `omarchy-enterprise-windows --scan` asks the starter in the VM (it opens the shared app connection, and the
    VM, if needed); the answer is apps.json (or apps-error.txt) in the private queue. Apps already open stay
    open, and the connection is left running for the apps opened next."""
    import time
    if not tools()["vm"]:
        raise RuntimeError("the Windows VM launcher is not configured")
    queue = queue_dir()
    for name in ("apps.json", "apps-error.txt"):
        (queue / name).unlink(missing_ok=True)
    process = popen([VM_LAUNCHER, "--scan"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, start_new_session=True)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if (queue / "apps.json").exists() or (queue / "apps-error.txt").exists():
            break
        code = process.poll()
        if code is not None and code != 0:
            raise RuntimeError("the VM did not open the Windows apps connection (is RemoteApp allowed in the VM? "
                               "Close an open Windows desktop session first)")
        time.sleep(poll)
    if (queue / "apps-error.txt").exists():
        raise RuntimeError("PowerShell in the VM could not list the programs")
    try:
        raw = (queue / "apps.json").read_bytes()[:8_000_000]
    except OSError:
        raise RuntimeError("the VM did not answer in time") from None
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise RuntimeError("the list returned by the VM is not readable") from None
    found = parse_found(data)
    try:
        from . import winapp_watch
        winapp_watch.save_found(found)
    except OSError:
        pass
    return found


def parse_found(data):
    """The programs listed by the VM, checked: [{"name", "program", "icon"}] sorted by name."""
    out, seen = [], set()
    for item in data if isinstance(data, list) else [data]:
        if not isinstance(item, dict):
            continue
        name, program = str(item.get("name", "")).strip()[:MAX_NAME], str(item.get("program", "")).strip()
        if name and not re.search(r"[\x00-\x1f]", name) and WINDOWS_PATH.fullmatch(program) and program.lower() not in seen:
            seen.add(program.lower())
            out.append({"name": name, "program": program, "icon": check_icon(item.get("icon"))})
    return sorted(out, key=lambda a: a["name"].lower())
