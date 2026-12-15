# SPDX-License-Identifier: MIT
"""oe.wine_apps: Windows apps with Wine (umu-launcher), the engine of each app and its Group Policy."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from oe import group_policy as gp
from oe import services_apply as sa
from oe import windows_apps as wa
from oe import wine_apps as wine

ROOT = Path(__file__).resolve().parents[1]
K = "Software\\Policies\\OmarchyEnterprise"
WORD = "C:\\Program Files\\Microsoft Office\\root\\Office16\\WINWORD.EXE"
TOOL = "C:\\Program Files\\Tool\\tool.exe"


def policy(**values):
    base = {"default_engine": "auto", "allow_user_choice": True, "engines": {}, "installer_share": ""}
    return dict(base, **values)


class EngineTests(unittest.TestCase):
    def test_automatic_follows_the_profile_and_the_vm(self):
        self.assertEqual(wine.engine({"profile": "7zip"})[0], "wine")
        self.assertEqual(wine.engine({"program": WORD})[0], "vm")
        self.assertEqual(wine.engine({"program": TOOL}, vm_available=True)[:2], ("vm", "automatic"))
        self.assertEqual(wine.engine({"program": TOOL}, vm_available=False)[0], "wine")

    def test_a_program_that_needs_the_vm_never_runs_with_wine_by_user_choice(self):
        chosen, source, note = wine.engine({"program": WORD, "engine": "wine"})
        self.assertEqual((chosen, source), ("vm", "user"))
        self.assertIn("Microsoft 365", note)
        # Only an explicit rule of Group Policy can ask for it (the administrator's decision)
        self.assertEqual(wine.engine({"program": WORD}, policy(engines={"winword.exe": "wine"}))[:2], ("wine", "policy"))

    def test_policy_rules_default_and_user_choice(self):
        self.assertEqual(wine.engine({"profile": "7zip", "engine": "wine"}, policy(engines={"7zip": "vm"}))[:2], ("vm", "policy"))
        self.assertEqual(wine.engine({"program": TOOL, "engine": "wine"}, policy(default_engine="vm"))[:2], ("wine", "user"))
        locked = policy(default_engine="vm", allow_user_choice=False)
        self.assertEqual(wine.engine({"program": TOOL, "engine": "wine"}, locked)[:2], ("vm", "policy"))
        self.assertEqual(wine.engine({"program": TOOL}, policy(default_engine="auto"), vm_available=False)[:2],
                         ("wine", "automatic"))

    def test_read_policy_drops_invalid_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "p.json"
            path.write_text(json.dumps({"default_engine": "bogus", "engines": {"7ZIP": "Wine", "x": "nope"},
                                        "allow_user_choice": False}))
            self.assertEqual(wine.read_policy(path), {"default_engine": "auto", "allow_user_choice": False,
                                                      "engines": {"7zip": "wine"}, "installer_share": "",
                                                      "wine_runtime": "system"})
            self.assertIsNone(wine.read_policy(Path(directory) / "missing.json"))

    def test_paths_stay_inside_the_prefix(self):
        self.assertEqual(wine.linux_path("/p", TOOL), Path("/p/drive_c/Program Files/Tool/tool.exe"))
        for bad in ("D:\\Tool\\tool.exe", "C:\\..\\etc\\passwd.exe"):
            with self.assertRaises(ValueError):
                wine.linux_path("/p", bad)

    def test_shared_folder(self):
        self.assertEqual(wine.parse_unc("\\\\files.example.com\\software\\windows-apps"),
                         ("files.example.com", "software", "windows-apps"))
        self.assertIsNone(wine.parse_unc("/srv/software"))
        listing = ("  .                                   D        0  Mon Dec 14 10:00:00 2026\n"
                   "  7z2409-x64.exe                      A  1590000  Mon Dec 14 10:00:00 2026\n"
                   "  WinSCP-6.3.5-Setup.exe              A 11000000  Mon Dec 14 10:00:00 2026\n"
                   "  readme.txt                          A      100  Mon Dec 14 10:00:00 2026\n")
        calls = []

        def run(args, **kwargs):
            calls.append(args)
            return SimpleNamespace(returncode=0, stdout=listing, stderr="")
        share = "\\\\files.example.com\\software\\windows-apps"
        self.assertEqual(wine.share_installers(share, wine.profile("7zip"), run=run), ["7z2409-x64.exe"])
        self.assertEqual(wine.share_installers(share, None, run=run), ["7z2409-x64.exe", "WinSCP-6.3.5-Setup.exe"])
        self.assertIn("--use-kerberos=required", calls[0])
        with self.assertRaises(ValueError):
            wine.fetch_installer(share, "..\\x.exe", run=run)


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.home / "c"), "XDG_DATA_HOME": str(self.home / "d"),
                                                "XDG_STATE_HOME": str(self.home / "s"), "XDG_RUNTIME_DIR": str(self.home)})
        self.env.start()
        self.patches = [mock.patch.object(wa, "tools", return_value={"vm": True, "freerdp": True}),
                        mock.patch.object(wine, "tools", return_value={"wine": True, "winetricks": True, "umu": True,
                                                                         "smbclient": True}),
                        mock.patch.object(wine, "POLICY", str(self.home / "policy.json"))]
        for patch in self.patches:
            patch.start()
        self.installer = self.home / "7z2409-x64.exe"
        self.installer.write_bytes(b"MZ")
        proton = self.home / "d/Steam/compatibilitytools.d/UMU-Proton-9.0-3"
        proton.mkdir(parents=True)
        (proton / "proton").write_text("")
        self.proton = proton

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.env.stop()

    def fake_runner(self, creates, code=0):
        """subprocess.run of the install: creates the program when the installer runs."""
        calls = []

        def run(args, env=None, **kwargs):
            calls.append((args, env))
            if args[0] == "wine" and args[1:2] == ["--version"]:
                return SimpleNamespace(returncode=0, stdout="wine-11.23\n", stderr="")
            installing = (args[0] in ("wine", "umu-run") and args[1] not in ("createprefix",)
                          and not args[1].endswith("winetricks"))
            if installing and creates:
                target = Path(env["WINEPREFIX"]) / "drive_c" / creates
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"MZ")
            return SimpleNamespace(returncode=code if installing else 0, stdout="", stderr="last line of wine\n")
        return run, calls

    def test_system_wine_install_gets_own_prefix_log_and_menu_entry(self):
        run, calls = self.fake_runner("Program Files/7-Zip/7zFM.exe")
        with mock.patch.object(wine.subprocess, "run", run):
            app = wa.add_wine("7zip", self.installer)
        commands = [c[0] for c in calls]
        self.assertEqual(commands[0], ["wineboot", "--init"])
        self.assertIn(["wine", str(self.installer), "/S"], commands)
        self.assertIn(["wineserver", "-w"], commands)  # waits for child processes of the installer
        env = calls[0][1]
        self.assertEqual((env["WINEPREFIX"], env["WINEDEBUG"]), (str(wine.prefix_dir("7-zip")), "-all"))
        self.assertNotIn("GAMEID", env)
        self.assertEqual(oct(wine.prefix_dir("7-zip").stat().st_mode & 0o777), "0o700")
        self.assertEqual((app["kind"], app["program"], app["runtime"], app["wine_version"]),
                         ("app", "C:\\Program Files\\7-Zip\\7zFM.exe", "system", "wine-11.23"))
        record = wine.log_path("7-zip")
        self.assertEqual(oct(record.stat().st_mode & 0o777), "0o600")
        self.assertIn("$ installer (exit 0)", record.read_text())
        desktop = wa.desktop_path(app["id"]).read_text()
        self.assertIn("Comment=Windows app (Wine on this PC)\n", desktop)
        self.assertIn("StartupWMClass=7zfm.exe\n", desktop)
        started = []
        wa.run(app["id"], popen=lambda args, **kw: started.append((args, kw)))
        self.assertEqual(started[0][0][0], "wine")
        self.assertTrue(started[0][0][1].endswith("drive_c/Program Files/7-Zip/7zFM.exe"))
        wa.remove(app["id"])
        self.assertFalse(wine.prefix_dir("7-zip").exists())
        self.assertFalse(record.exists())

    def test_msi_with_system_wine_and_failure_names_the_log(self):
        msi = self.home / "putty-64bit-0.83-installer.msi"
        msi.write_bytes(b"x")
        run, calls = self.fake_runner(None, code=1)
        with mock.patch.object(wine.subprocess, "run", run):
            with self.assertRaises(RuntimeError) as failure:
                wa.add_wine("putty", msi)
        msiexec = next(c[0] for c in calls if "msiexec" in c[0])
        self.assertEqual(msiexec[:3], ["wine", "msiexec", "/i"])
        self.assertTrue(msiexec[3].startswith("Z:\\"))
        self.assertEqual(msiexec[-1], "/qn")
        self.assertIn("last line of wine", str(failure.exception))
        self.assertIn(str(wine.log_path("putty")), str(failure.exception))
        self.assertFalse(wine.prefix_dir("putty").exists())
        self.assertEqual(wa.load(), [])

    def test_umu_runtime_by_group_policy_pins_proton_and_runs_msiexec_by_path(self):
        Path(wine.POLICY).write_text(json.dumps({"wine_runtime": "umu"}))
        msi = self.home / "putty-64bit-0.83-installer.msi"
        msi.write_bytes(b"x")
        run, calls = self.fake_runner("Program Files/PuTTY/putty.exe")
        with mock.patch.object(wine.subprocess, "run", run):
            app = wa.add_wine("putty", msi)
        commands = [c[0] for c in calls]
        self.assertEqual(commands[0], ["umu-run", "createprefix"])
        msiexec = next(c for c in commands if c[0] == "umu-run" and c[1].endswith("msiexec.exe"))
        self.assertTrue(msiexec[1].endswith("drive_c/windows/system32/msiexec.exe"))
        self.assertEqual(calls[0][1]["GAMEID"], "umu-default")
        self.assertNotIn(["wineserver", "-w"], commands)
        self.assertEqual((app["runtime"], app["proton"]), ("umu", str(self.proton)))
        started = []
        wa.run(app["id"], popen=lambda args, **kw: started.append((args, kw)))
        self.assertEqual(started[0][0][0], "umu-run")
        self.assertEqual(started[0][1]["env"]["PROTONPATH"], str(self.proton))

    def test_program_without_installation_is_copied_into_its_prefix(self):
        folder = self.home / "usb" / "tools"
        (folder / "data").mkdir(parents=True)
        exe = folder / "netscan.exe"
        exe.write_bytes(b"MZ")
        (folder / "helper.dll").write_bytes(b"MZ")
        (folder / "data" / "settings.ini").write_text("x")
        (folder / "outside").symlink_to(self.home)
        run, calls = self.fake_runner(None)
        with mock.patch.object(wine.subprocess, "run", run):
            single = wa.add_wine(wine.PORTABLE, exe, "Net scan")
            whole = wa.add_wine(wine.PORTABLE, exe, "Net scan full", whole_folder=True)
        self.assertEqual(calls[0][0], ["wineboot", "--init"])
        self.assertEqual((single["program"], single["engine"], single["runtime"]),
                         ("C:\\Programs\\net-scan\\netscan.exe", "wine", "system"))
        copied = wine.prefix_dir("net-scan") / "drive_c/Programs/net-scan"
        self.assertEqual(sorted(f.name for f in copied.iterdir()), ["netscan.exe"])
        full = wine.prefix_dir("net-scan-full") / "drive_c/Programs/net-scan-full"
        self.assertTrue((full / "helper.dll").is_file() and (full / "data/settings.ini").is_file())
        self.assertFalse((full / "outside").exists())  # links are not followed out of the folder
        exe.unlink()  # the original may go away (USB stick)
        started = []
        wa.run(single["id"], popen=lambda args, **kw: started.append(args))
        self.assertTrue(started[0][1].endswith("drive_c/Programs/net-scan/netscan.exe"))

    def test_other_program_that_installs_nothing_is_kept_as_a_program_without_installation(self):
        vnc = self.home / "UltraVNC_Viewer.exe"
        vnc.write_bytes(b"MZ")
        run, _calls = self.fake_runner(None)
        with mock.patch.object(wine.subprocess, "run", run):
            app = wa.add_wine("", vnc, "VNC viewer")
        self.assertEqual(app["program"], "C:\\Programs\\vnc-viewer\\UltraVNC_Viewer.exe")
        self.assertTrue((wine.prefix_dir("vnc-viewer") / "drive_c/Programs/vnc-viewer/UltraVNC_Viewer.exe").is_file())
        self.assertIn("runs without installation", wine.log_path("vnc-viewer").read_text())
        self.assertEqual(oct(wa.desktop_path(app["id"]).stat().st_mode & 0o777), "0o644")

    def test_other_program_uses_the_one_program_the_installer_added(self):
        run, _calls = self.fake_runner("Program Files/Tool/tool.exe")
        with mock.patch.object(wine.subprocess, "run", run):
            app = wa.add_wine("", self.installer, "Tool")
        self.assertEqual(app["program"], "C:\\Program Files\\Tool\\tool.exe")

    def test_program_without_installation_refuses_wide_folders_and_non_programs(self):
        run, _calls = self.fake_runner(None)
        loose = self.home / "loose.exe"
        loose.write_bytes(b"MZ")
        with mock.patch.object(wine.subprocess, "run", run), mock.patch.object(wine.Path, "home", return_value=self.home):
            with self.assertRaises(ValueError):
                wa.add_wine(wine.PORTABLE, loose, "Loose", whole_folder=True)
            with self.assertRaises(ValueError):
                wa.add_wine(wine.PORTABLE, self.home / "notes.txt", "Notes")
        self.assertEqual(wa.load(), [])

    def test_missing_wine_is_explained(self):
        with mock.patch.object(wine, "tools", return_value={"wine": False, "winetricks": False, "umu": False, "smbclient": False}):
            with self.assertRaises(RuntimeError) as failure:
                wa.add_wine("7zip", self.installer)
        self.assertIn("sudo pacman -S wine", str(failure.exception))

    def test_profiles_that_need_the_vm_are_not_installed_with_wine(self):
        with self.assertRaises(ValueError):
            wa.add_wine("teams", self.installer)

    def test_engine_choice_and_policy_lock(self):
        vm_app = wa.add_vm("Tool", TOOL)
        with self.assertRaises(ValueError):  # not installed with Wine
            wa.set_engine(vm_app["id"], "wine")
        self.assertEqual(wa.set_engine(vm_app["id"], "vm")["engine"], "vm")
        Path(wine.POLICY).write_text(json.dumps({"default_engine": "vm", "allow_user_choice": False}))
        with self.assertRaises(ValueError):
            wa.set_engine(vm_app["id"], "auto")
        self.assertEqual(wa.effective(vm_app)[:2], ("vm", "policy"))

    def test_apps_of_earlier_versions_still_load(self):
        wa.config_path().parent.mkdir(parents=True)
        wa.config_path().write_text(json.dumps({"apps": [{"id": "excel", "kind": "vm", "name": "Excel", "program": WORD}]}))
        self.assertEqual([a["id"] for a in wa.load()], ["excel"])


class ProfileListTests(unittest.TestCase):
    def test_profiles_are_complete_and_honest(self):
        ids = [p["id"] for p in wine.PROFILES]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn(wine.PORTABLE, ids)
        for p in wine.PROFILES:
            if p["engine"] == "vm":
                self.assertTrue(p["reason"])
                self.assertFalse(p.get("tested"))
            elif p["id"] != "dotnet":
                self.assertTrue(p["installer"] and p["programs"])
                for program in p["programs"]:
                    wine.linux_path("/p", program)
        self.assertEqual(sorted(p["id"] for p in wine.PROFILES if p.get("tested")), ["7zip", "putty"])
        self.assertEqual(wine.profile_of({"program": "C:\\Program Files (x86)\\Adobe\\Reader\\AcroRd32.exe"})["id"], "acrobat")
        self.assertEqual(wine.profile_of({"program": "C:\\Program Files\\WinMerge\\WinMergeU.exe"})["id"], "winmerge")


class GroupPolicyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_settings_from_registry_pol(self):
        keys = gp.merge([({"name": "Apps"}, [
            (K + "\\WindowsApps", "Enabled", 1), (K + "\\WindowsApps", "DefaultEngine", "vm".encode("utf-16-le") + b"\0\0"),
            (K + "\\WindowsApps", "AllowUserChoice", 0),
            (K + "\\WindowsApps", "InstallerShare", "\\\\files.example.com\\software"),
            (K + "\\WindowsApps\\Engines", "**delvals.", b" \x00"),
            (K + "\\WindowsApps\\Engines", "7zip", "wine"), (K + "\\WindowsApps\\Engines", "WINWORD.EXE", "vm"),
            (K + "\\WindowsApps\\Engines", "bad", "maybe"), (K + "\\WindowsApps", "WineRuntime", "umu")])])
        self.assertEqual(gp.settings(keys, "example.com")["winapps"], {
            "default_engine": "vm", "allow_user_choice": False, "installer_share": "\\\\files.example.com\\software",
            "engines": {"7zip": "wine", "winword.exe": "vm"}, "wine_runtime": "umu"})
        off = gp.merge([({"name": "Off"}, [(K + "\\WindowsApps", "Enabled", 0)])])
        self.assertNotIn("winapps", gp.settings(off, "example.com"))

    def test_policy_file_written_once_and_removed_when_no_longer_configured(self):
        host = sa.Host(self.root)
        wanted = {"winapps": {"default_engine": "wine", "allow_user_choice": True, "engines": {}, "installer_share": ""}}
        lines, changed, errors = gp.apply(host, sa._write, sa._restore, sa._ok, wanted)
        path = host.path(wine.POLICY)
        self.assertEqual((changed, errors), (["winapps"], []))
        self.assertEqual(oct(path.stat().st_mode & 0o777), "0o644")
        self.assertEqual(wine.read_policy(path)["default_engine"], "wine")
        self.assertEqual(gp.apply(host, sa._write, sa._restore, sa._ok, wanted)[1], [])
        lines, changed, errors = gp.apply(host, sa._write, sa._restore, sa._ok, {}, previous=wanted)
        self.assertEqual(changed, ["winapps"])
        self.assertFalse(path.exists())

    def test_template_defines_the_policy_in_both_languages(self):
        admx = (ROOT / "group-policy/OmarchyEnterprise.admx").read_text()
        self.assertIn('key="Software\\Policies\\OmarchyEnterprise\\WindowsApps\\Engines" explicitValue="true"', admx)
        for language in ("en-US", "it-IT"):
            adml = (ROOT / f"group-policy/{language}/OmarchyEnterprise.adml").read_text()
            for ident in ("WindowsApps", "WindowsApps_Help", "EngineAuto", "EngineWine", "EngineVm", "DefaultEngine",
                          "AllowUserChoice", "Engines", "InstallerShare", "WineRuntime",
                          "WineRuntimeSystem", "WineRuntimeUmu"):
                self.assertIn(f'<string id="{ident}">', adml)
            self.assertIn('<presentation id="WindowsApps">', adml)


if __name__ == "__main__":
    unittest.main()
