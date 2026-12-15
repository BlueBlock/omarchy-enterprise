# Windows VM launcher

`omarchy-enterprise-windows` opens a Windows virtual machine that runs in a Docker container
([dockur/windows](https://github.com/dockur/windows)) with its RDP port published on localhost.

- If the VM is off, the launcher starts it (`omarchy-enterprise-windows-start.service`) and waits for it.
  The unit stays active while Windows runs: when the workstation shuts down or reboots, Windows receives an
  orderly shutdown and has up to 120 s to close before Docker stops.
  A polkit rule lets **any user seated at the workstation** (local or domain account) start or shut down
  that VM; it grants nothing else (no Docker group, no other units).
- **Domain users** sign in to the VM with the **same account** they use on Omarchy (`user@domain`, for any
  domain; `DOMAIN_NETBIOS` switches to `NETBIOS\user`), as on a domain-joined Windows PC; the VM must be joined
  to the domain (`DOMAIN_LOGIN=yes`, the default).
- The first time, each user is asked for the password (local users also for the Windows account; the Linux
  user name is suggested). The password is kept in the user's keyring (libsecret) and is never put on a command line.
- Problems are reported with desktop notifications.

## Setup

```sh
sudo install -Dm644 /usr/share/omarchy-enterprise/windows-vm.conf.example /etc/omarchy-enterprise/windows-vm.conf
sudoedit /etc/omarchy-enterprise/windows-vm.conf     # container name, certificate fingerprint
```

Keep the VM's RDP port bound to `127.0.0.1`. Set `CERT_FINGERPRINT` to the SHA-256 fingerprint of the VM's
RDP certificate; when it is empty FreeRDP trusts the certificate on first use.

### Domain users who are not administrators

Windows lets into Remote Desktop only administrators and members of its local group *Remote Desktop
Users*. For every domain user of this PC, run once in the VM, in PowerShell as an administrator
(the SID works whatever the language of Windows):

```powershell
Add-LocalGroupMember -SID S-1-5-32-555 -Member "EXAMPLE\Domain Users"
Get-LocalGroupMember -SID S-1-5-32-555
```

The VM listens on `127.0.0.1` only: it is reachable by the users signed in to this PC, not from the network.

## Use

| Command | Effect |
|---|---|
| `omarchy-enterprise-windows` (menu entry **Windows**) | start the VM if needed and connect |
| `omarchy-enterprise-windows --stop` | shut the VM down |
| `omarchy-enterprise-windows --forget-password` | forget this user's Windows account and password |
| `omarchy-enterprise-windows --prestart` | start the VM in the background (run at login, see below) |

Windows 11 allows one interactive remote session: when a second user connects, the first is disconnected.


## Windows apps on Omarchy (RemoteApp)

Programs installed in the VM (Office, a management program, anything with an .exe) can open as their own
windows on Omarchy, with an icon in the menu, without showing the Windows desktop and without installing
anything on Omarchy. The VM starts by itself in the background when an app is opened.

1. **Once, in the VM** (Windows 10/11 Pro or Enterprise): Command Prompt as administrator:

   ```
   reg add "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Terminal Server\TSAppAllowList" /v fDisabledAllowList /t REG_DWORD /d 1 /f
   reg add "HKLM\SOFTWARE\Policies\Microsoft\Windows NT\Terminal Services" /v fAllowUnlistedRemotePrograms /t REG_DWORD /d 1 /f
   schtasks /Create /TN "OmarchyEnterprise-TimeSync" /SC MINUTE /MO 1 /RU SYSTEM /TR "w32tm /resync /nowait" /F
   ```

   The third line keeps the Windows clock right after the VM resumes from suspension (see below); domain
   logons fail when the clock is more than 5 minutes off.
2. **Control Center → Windows VM → Windows apps on Omarchy**: *Find the apps installed in the VM* (the hidden
   PowerShell of the apps connection lists the Start menu programs of the VM, with their icons; open apps stay
   open), or choose a common one (Word, Excel, PowerPoint,
   Outlook…), or type the path of any program; **Add to the menu**.
3. Open the app from the Omarchy menu like any other.

Command line: `omarchy-enterprise winapp list | add NAME PATH | remove ID | run ID [FILE] | presets | scan | doctor`.

Notes: an app opens only when no full Windows desktop session of the same account is open (close the
Windows window first). Each user has their own list (~/.config/omarchy-enterprise/windows-apps.json).
Windows sees the same account and password as the Windows icon.
Several apps (also several copies of the same one) can be open together: they share one connection and
one Windows session; a small hidden PowerShell in the VM starts each program you open. After the last app is closed the Windows session stays ready for 2 minutes, so an app opened again soon starts at once; then it is logged off. The app windows have
the Omarchy title bar and buttons like every other app and follow every Omarchy window mode (tiling,
scrolling, floating, full screen, workspaces); Windows still draws the app's own header inside. A newly opened
app joins the tiling (its dialogs float); Super+T floats it.
The Windows window follows the size Omarchy gives it (tiled, floating, resized) when every monitor has the same
scale. Known issue (1.2.0): after Edge's window is moved, part of it can look cut; closing and reopening Edge shows it
whole again.

### Suspension, start at login, reconnection

- **Suspension instead of shutdown**: after `SUSPEND_AFTER_MINUTES` (default 15) without any connection to the VM
  from this PC (no Windows app and no Windows desktop open, all users), the VM is suspended (`docker pause`: memory
  and open programs are kept, the VM uses no CPU). Opening an app resumes it instead of starting Windows again (not yet measured live).
  `SUSPEND_AFTER_MINUTES=0` turns this off. Checked every minute by `omarchy-enterprise-windows-idle.timer`.
  A real hibernation to disk (libvirt *managedsave*) is not possible: the VM runs in a Docker container.
- **Start at login**: `PRESTART=apps` (default) starts the VM in the background when a user who has Windows apps of
  the VM in the menu logs in, so the first app opens quickly; `all` for every user, `no` never.
- **Reconnection**: after a short network break, a PC suspend or a VM resume the apps connection reconnects by
  itself (FreeRDP auto-reconnect, then up to 3 new attempts on the same Windows session, where the apps are still
  open).

### Window classes, opening files, HiDPI

- Each app window has its own window class `oe-winapp-<app id>` (programs that are not in the menu:
  `oe-winapp-<program name>`), on the one shared connection: the dock groups them and window rules can tell
  Word from Excel. The hidden PowerShell writes which program owns each window title; Omarchy sets the class.
- **Open with**: menu entries accept a file (`omarchy-enterprise winapp run ID FILE`, or *Open with* in the file
  manager for the types the program knows: Word, Excel, PowerPoint, PDF…). The home folder is shared with the
  apps session as `\\tsclient\home`, so `~/Documents/a.docx` opens as `\\tsclient\home\Documents\a.docx`.
  Only files in the home folder. Wine apps get the file as `Z:\…`.
- **HiDPI**: Windows draws the apps at the scale of the Omarchy monitor (`/scale-desktop`, any percentage, for
  example 125% or 150%).
- The list of the VM's programs is refreshed by itself once per apps connection; the Control Center shows the
  last one.
- **Fallback**: without XWayland or `xfreerdp3`, the Windows icon opens the Windows desktop with `sdl-freerdp3`
  (native Wayland); RemoteApp windows need `xfreerdp3`.

### Diagnosis

`omarchy-enterprise winapp doctor` (also **Diagnose Windows apps** in the Control Center) checks: VM running,
suspended or stopped, the RDP port taken by another service, the FreeRDP client, the account and whether a
password is in the keyring (never shown), an open Windows desktop window (apps cannot open next to it), RemoteApp
not allowed in the VM, a refused logon, a Windows session left from an earlier connection, programs that did not
start, and menu apps that are no longer in the VM. Exit code 1 when a problem is found.

## Windows apps with Wine (no VM)

Programs that work with Wine can run on Omarchy itself: they open in a moment, use little memory and the VM
stays off. Each app is installed in a Wine prefix of its own (`~/.local/share/omarchy-enterprise/wine/<app>`).

Wine runtime (Group Policy, *Wine runtime for new apps*):

- **System** (default): the `wine` package of the PC. Signed Arch packages, nothing downloaded when apps are
  installed or opened. An update of `wine` may change how an app behaves (the version used at install time is
  recorded in the app list).
- **umu-launcher**: each app keeps the Proton build it was installed with, isolated from updates. It downloads
  the Steam Linux Runtime from `repo.steampowered.com` (once per user, about 1 GB with Proton); company firewalls
  often block it as the application *Steam* (category *Game*): allow that host first.

1. An administrator installs Wine once: `sudo pacman -S wine wine-mono wine-gecko winetricks` (for umu-launcher:
   `sudo pacman -S umu-launcher`, multilib; choose the 32-bit Vulkan driver of the PC's GPU when asked).
2. **Control Center → Windows VM → Add a Windows app with Wine**: choose a profile (7-Zip, PuTTY, WinSCP,
   Notepad++, older .NET Framework 4.x program) or *Other program…*, then the installer: a file, or **From the
   shared folder** when Group Policy names one (read with your Kerberos ticket). Nothing is downloaded from the
   internet. **Install and add to the menu**.
3. The app is in the Omarchy menu with the RemoteApps; each app has **Open with: Automatic / Wine / Windows VM**.

Honest compatibility: profiles say what works with Wine; programs that need the VM are never opened with Wine by
a user's choice. A program without a profile can be tried, without promises. The page also names the Linux program
doing the same job.

| Profile | With Wine | On Linux there is also |
|---|---|---|
| 7-Zip, PuTTY | tested on Omarchy Enterprise | 7zip / File Roller, putty / ssh |
| WinSCP, Notepad++, KeePass 2, IrfanView, WinMerge, Sumatra PDF | reported working by the Wine community: to be tried | FileZilla, Omarchy editors, KeePassXC, image viewer, Meld, PDF viewer |
| Older .NET Framework 4.x programs | installs .NET 4.8 first (about 10 minutes); WinForms mostly works, WPF often not | |
| Microsoft 365 / Office, Teams, Adobe Acrobat, anti-cheat / DRM / kernel drivers, USB license keys, smart card signing, device drivers | **needs the Windows VM** | |

**Program without installation (.exe)**: a program that runs by itself (no installer) is copied into the app's own
prefix (`C:\Programs\<app>`), with its whole folder if it needs the files next to it; the original can then stay on
a USB stick or a network folder. Command line: `winapp add-wine FILE.exe --portable [--folder] --name NAME`.

**Automatic**: the profile decides; a program without a profile opens in the VM, or with Wine when the PC has
no VM. The administrator decides centrally with Group Policy (*Windows apps: Wine or Windows VM*): default
engine, rules per app (value name = profile such as `7zip` or program file such as `winword.exe`; value =
`auto`, `wine` or `vm`), whether users may change it, shared folder of the installers.

Command line: `omarchy-enterprise winapp profiles | add-wine INSTALLER [--profile ID] [--name N]
[--program PATH] [--from-share] | installers [--profile ID] | engine ID auto|wine|vm`.
