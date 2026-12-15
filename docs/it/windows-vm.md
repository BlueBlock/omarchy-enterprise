# Lanciatore della VM Windows

`omarchy-enterprise-windows` apre una macchina virtuale Windows che gira in un container Docker
([dockur/windows](https://github.com/dockur/windows)) con la porta RDP pubblicata su localhost.

- Se la VM è spenta, il lanciatore la avvia (`omarchy-enterprise-windows-start.service`) e attende che sia pronta.
  La unit resta attiva finché Windows è acceso: allo spegnimento o al riavvio della postazione Windows riceve
  uno spegnimento ordinato e ha fino a 120 s per chiudersi prima che Docker si fermi.
  Una regola polkit consente a **ogni utente seduto alla postazione** (locale o di dominio) di avviare o
  spegnere quella VM; non concede altro (nessun gruppo docker, nessun'altra unit).
- Gli **utenti di dominio** entrano nella VM con **lo stesso account** usato su Omarchy (`utente@dominio`, per qualsiasi
  dominio; con `DOMAIN_NETBIOS` diventa `NETBIOS\utente`), come su un PC Windows nel dominio; la VM deve essere
  unita al dominio (`DOMAIN_LOGIN=yes`, predefinito).
- La prima volta ogni utente inserisce la password (gli utenti locali anche l'account Windows; viene proposto il
  nome utente Linux).
  La password resta nel portachiavi dell'utente (libsecret) e non passa mai sulla riga di comando.
- Gli errori sono segnalati con notifiche.

## Configurazione

```sh
sudo install -Dm644 /usr/share/omarchy-enterprise/windows-vm.conf.example /etc/omarchy-enterprise/windows-vm.conf
sudoedit /etc/omarchy-enterprise/windows-vm.conf     # nome del container, impronta del certificato
```

Tieni la porta RDP della VM legata a `127.0.0.1`. Imposta `CERT_FINGERPRINT` con l'impronta SHA-256 del
certificato RDP della VM; se è vuota FreeRDP si fida del certificato al primo uso.

### Utenti di dominio che non sono amministratori

Windows fa entrare in Desktop remoto solo gli amministratori e i membri del gruppo locale *Utenti
desktop remoto*. Per tutti gli utenti di dominio di questo PC, esegui una volta nella VM, in
PowerShell come amministratore (il SID vale per qualsiasi lingua di Windows):

```powershell
Add-LocalGroupMember -SID S-1-5-32-555 -Member "EXAMPLE\Domain Users"
Get-LocalGroupMember -SID S-1-5-32-555
```

La VM ascolta solo su `127.0.0.1`: la raggiungono gli utenti che hanno fatto l'accesso a questo PC, non la rete.

## Uso

| Comando | Effetto |
|---|---|
| `omarchy-enterprise-windows` (voce di menu **Windows**) | avvia la VM se serve e si collega |
| `omarchy-enterprise-windows --stop` | spegne la VM |
| `omarchy-enterprise-windows --forget-password` | dimentica account e password Windows di questo utente |
| `omarchy-enterprise-windows --prestart` | avvia la VM in background (eseguito all'accesso, vedi sotto) |

Windows 11 consente una sola sessione remota interattiva: se si collega un secondo utente, il primo viene scollegato.


## App Windows su Omarchy (RemoteApp)

I programmi installati nella VM (Office, un gestionale, qualsiasi programma con un .exe) possono aprirsi come
finestre proprie su Omarchy, con un'icona nel menu, senza mostrare il desktop di Windows e senza installare
nulla su Omarchy. La VM parte da sola in background quando apri un'app.

1. **Una volta sola, nella VM** (Windows 10/11 Pro o Enterprise): Prompt dei comandi come amministratore:

   ```
   reg add "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Terminal Server\TSAppAllowList" /v fDisabledAllowList /t REG_DWORD /d 1 /f
   reg add "HKLM\SOFTWARE\Policies\Microsoft\Windows NT\Terminal Services" /v fAllowUnlistedRemotePrograms /t REG_DWORD /d 1 /f
   schtasks /Create /TN "OmarchyEnterprise-TimeSync" /SC MINUTE /MO 1 /RU SYSTEM /TR "w32tm /resync /nowait" /F
   ```

   La terza riga tiene giusto l'orologio di Windows quando la VM riprende dalla sospensione (vedi sotto); gli
   accessi di dominio falliscono con un orologio sbagliato di oltre 5 minuti.
2. **Centro di controllo → VM Windows → App Windows su Omarchy**: *Trova le app installate nella VM* (il
   PowerShell nascosto della connessione delle app elenca i programmi del menu Start della VM, con le loro icone;
   le app aperte restano aperte), oppure scegli uno comune (Word, Excel,
   PowerPoint, Outlook…), oppure scrivi il percorso di qualsiasi programma; **Aggiungi al menu**.
3. Apri l'app dal menu di Omarchy come tutte le altre.

Riga di comando: `omarchy-enterprise winapp list | add NOME PERCORSO | remove ID | run ID [FILE] | presets | scan | doctor`.

Note: un'app si apre solo se non c'è un desktop Windows completo aperto con lo stesso account (chiudi prima
la finestra di Windows). Ogni utente ha il proprio elenco (~/.config/omarchy-enterprise/windows-apps.json).
Windows riceve lo stesso account e la stessa password dell'icona Windows.
Più app (anche più copie della stessa) possono essere aperte insieme: condividono una connessione e una
sessione Windows; un piccolo PowerShell nascosto nella VM avvia ogni programma che apri. Dopo la chiusura dell'ultima app la sessione Windows resta pronta per 2 minuti, così un'app riaperta subito parte senza attesa; poi viene chiusa. Le
finestre delle app hanno la barra del titolo e i pulsanti di Omarchy come ogni altra app e seguono tutte le modalità di finestra di
Omarchy (affiancate, scorrimento, flottanti, tutto schermo, workspace); dentro resta l'intestazione dell'app Windows.
Un'app appena aperta entra nella disposizione affiancata (le sue finestre di dialogo restano flottanti); Super+T la rende flottante.
La finestra Windows segue la dimensione data da Omarchy (affiancata, flottante, ridimensionata) se tutti i monitor
hanno la stessa scala. Problema noto (1.2.0): dopo aver spostato la finestra di Edge, una parte può apparire tagliata;
chiudere e riaprire Edge la mostra di nuovo intera.

### Sospensione, avvio all'accesso, riconnessione

- **Sospensione invece dello spegnimento**: dopo `SUSPEND_AFTER_MINUTES` (predefinito 15) senza connessioni alla VM
  da questo PC (nessuna app Windows e nessun desktop Windows aperto, tutti gli utenti) la VM viene sospesa
  (`docker pause`: memoria e programmi aperti restano, la VM non usa CPU). Aprire un'app la riprende in meno di un
  secondo. `SUSPEND_AFTER_MINUTES=0` la disattiva. Controllo ogni minuto con `omarchy-enterprise-windows-idle.timer`.
  Un vero salvataggio su disco (libvirt *managedsave*) non è possibile: la VM gira in un container Docker.
- **Avvio all'accesso**: `PRESTART=apps` (predefinito) avvia la VM in background quando accede un utente che ha app
  della VM nel menu, così la prima app si apre subito; `all` per tutti, `no` mai.
- **Riconnessione**: dopo una breve interruzione di rete, una sospensione del PC o la ripresa della VM la connessione
  delle app si ricollega da sola (riconnessione automatica di FreeRDP, poi fino a 3 nuovi tentativi sulla stessa
  sessione Windows, dove le app sono ancora aperte).

### Classi di finestra, apertura dei file, HiDPI

- Ogni finestra di app ha una classe propria `oe-winapp-<id app>` (programmi non nel menu: `oe-winapp-<nome programma>`)
  sulla stessa connessione condivisa: il dock le raggruppa e le regole delle finestre distinguono Word da Excel.
  Il PowerShell nascosto scrive quale programma possiede ogni titolo di finestra; Omarchy imposta la classe.
- **Apri con**: le voci di menu accettano un file (`omarchy-enterprise winapp run ID FILE`, oppure *Apri con* nel
  gestore file per i tipi che il programma conosce: Word, Excel, PowerPoint, PDF…). La cartella home è condivisa
  con la sessione delle app come `\\tsclient\home`, quindi `~/Documenti/a.docx` si apre come
  `\\tsclient\home\Documenti\a.docx`. Solo file nella cartella home. Le app Wine ricevono il file come `Z:\…`.
- **HiDPI**: Windows disegna le app alla scala del monitor Omarchy (`/scale-desktop`, qualsiasi percentuale, per
  esempio 125% o 150%).
- L'elenco dei programmi della VM si aggiorna da solo una volta per connessione delle app; il Centro di controllo
  mostra l'ultimo.
- **Ripiego**: senza XWayland o `xfreerdp3` l'icona Windows apre il desktop Windows con `sdl-freerdp3` (Wayland
  nativo); le finestre RemoteApp richiedono `xfreerdp3`.

### Diagnosi

`omarchy-enterprise winapp doctor` (anche **Diagnosi delle app Windows** nel Centro di controllo) controlla: VM
accesa, sospesa o spenta, porta RDP occupata da un altro servizio, client FreeRDP, account e presenza della password
nel portachiavi (mai mostrata), finestra del desktop Windows aperta (le app non possono aprirsi accanto), RemoteApp
non consentito nella VM, accesso rifiutato, sessione Windows rimasta da una connessione precedente, programmi non
partiti e app del menu non più presenti nella VM. Codice di uscita 1 se trova un problema.

## App Windows con Wine (senza VM)

I programmi che funzionano con Wine possono girare su Omarchy stesso: si aprono subito, usano poca memoria e la
VM resta spenta. Ogni app è installata in un prefisso Wine tutto suo (`~/.local/share/omarchy-enterprise/wine/<app>`).

Runtime Wine (Criteri di gruppo, *Runtime Wine per le nuove app*):

- **Sistema** (predefinito): il pacchetto `wine` del PC. Pacchetti Arch firmati, nessun download quando si
  installano o aprono le app. Un aggiornamento di `wine` può cambiare il comportamento di un'app (la versione usata
  all'installazione è registrata nell'elenco delle app).
- **umu-launcher**: ogni app tiene la versione di Proton con cui è stata installata, isolata dagli aggiornamenti.
  Scarica lo Steam Linux Runtime da `repo.steampowered.com` (una volta per utente, circa 1 GB con Proton); i firewall
  aziendali lo bloccano spesso come applicazione *Steam* (categoria *Game*): va consentito quell'host.

1. Un amministratore installa Wine una volta: `sudo pacman -S wine wine-mono wine-gecko winetricks` (per umu-launcher:
   `sudo pacman -S umu-launcher`, multilib; quando richiesto scegli il driver Vulkan a 32 bit della GPU del PC).
2. **Centro di controllo → VM Windows → Aggiungi un'app Windows con Wine**: scegli un profilo (7-Zip, PuTTY, WinSCP,
   Notepad++, vecchio programma .NET Framework 4.x) o *Altro programma…*, poi il programma di installazione: un file,
   oppure **Dalla cartella condivisa** se i Criteri di gruppo ne indicano una (letta con il tuo ticket Kerberos).
   Nulla viene scaricato da internet. **Installa e aggiungi al menu**.
3. L'app è nel menu di Omarchy insieme alle RemoteApp; ogni app ha **Apri con: Automatico / Wine / VM Windows**.

Compatibilità onesta: i profili dicono cosa funziona con Wine; i programmi che richiedono la VM non vengono mai aperti
con Wine per scelta dell'utente. Un programma senza profilo si può provare, senza garanzie. La pagina indica anche il
programma Linux equivalente.

| Profilo | Con Wine | Su Linux c'è anche |
|---|---|---|
| 7-Zip, PuTTY | provate su Omarchy Enterprise | 7zip / File Roller, putty / ssh |
| WinSCP, Notepad++, KeePass 2, IrfanView, WinMerge, Sumatra PDF | segnalate funzionanti dalla comunità Wine: da provare | FileZilla, editor di Omarchy, KeePassXC, visualizzatore di immagini, Meld, lettore PDF |
| Vecchi programmi .NET Framework 4.x | installa prima .NET 4.8 (circa 10 minuti); WinForms di solito va, WPF spesso no | |
| Microsoft 365 / Office, Teams, Adobe Acrobat, anti-cheat / DRM / driver del kernel, chiavette di licenza USB, firma con smart card, driver di periferiche | **richiede la VM Windows** | |

**Programma senza installazione (.exe)**: un programma che parte da solo (senza installer) viene copiato nel prefisso
dell'app (`C:\Programs\<app>`), con tutta la sua cartella se ha bisogno dei file accanto; l'originale può restare su
una chiavetta USB o in una cartella di rete. Riga di comando: `winapp add-wine FILE.exe --portable [--folder] --name NOME`.

**Automatico**: decide il profilo; un programma senza profilo si apre nella VM, oppure con Wine se il PC non ha la VM.
L'amministratore decide centralmente con i Criteri di gruppo (*App Windows: Wine o VM Windows*): motore predefinito,
regole per app (nome del valore = profilo come `7zip` o file del programma come `winword.exe`; valore = `auto`, `wine`
o `vm`), se gli utenti possono cambiarlo, cartella condivisa dei programmi di installazione.

Riga di comando: `omarchy-enterprise winapp profiles | add-wine INSTALLER [--profile ID] [--name N]
[--program PERCORSO] [--from-share] | installers [--profile ID] | engine ID auto|wine|vm`.
