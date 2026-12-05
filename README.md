# RescueTrack

RescueTrack nasce per offrire un modo semplice di **seguire le radio DMR su una mappa** e **salvare un log delle comunicazioni ricevute**. La console riunisce nel browser le ultime posizioni, i percorsi delle radio e gli eventi decodificati. Puoi filtrare il log ed esportarlo in CSV, oppure esportare percorsi e waypoint in GPX.

Con la versione **0.2.0**, la console web sostituisce l’applicazione desktop. Il server può funzionare su un computer senza ambiente grafico, mentre la console si apre via HTTPS dal browser. Su Chrome puoi anche installarla come app.

![Console web di RescueTrack con elenco radio, tracce, waypoint e log delle comunicazioni](docs/screenshots/console.png)

*Console web con due radio e posizioni simulate. Cartografia © OpenStreetMap contributors.*

Il progetto è in sviluppo. La ricezione GPS da una radio Hytera DMR su canale diretto è stata confrontata con SDRTrunk e verificata sulla mappa. La ricezione delle posizioni GPS funziona anche via ripetitore. L’invio periodico via ripetitore e i flussi della console con il decoder reale restano da verificare. [Stato delle prove](TASKS.md)

## Come funziona

1. **Ricezione.** Una chiavetta RTL-SDR ascolta passivamente un canale DMR alla volta. DSD-neo decodifica i rapporti ricevuti e RescueTrack legge il log delle posizioni e l’output diagnostico del decoder.
2. **Tracciamento.** RescueTrack associa ogni posizione valida all’ID della radio e aggiorna la mappa Leaflet. La traccia della sessione collega in ordine cronologico le posizioni ricevute via PTT e i waypoint, inclusi quelli dei rapporti dati NMEA/LOCN. Il marker e l’elenco radio mostrano l’ora e l’anzianità dell’ultima posizione.
3. **Registrazione.** La tabella mostra gli eventi decodificati, compresi quelli senza posizione valida. Le posizioni vengono salvate nella sessione attiva e nell’archivio GPX per radio. Per conservare una copia leggibile del log della console, usa **Esporta CSV**.

## Installazione e avvio

Linux è la piattaforma di riferimento. Serve Python 3.11 o successivo. Per generare il certificato HTTPS autofirmato serve OpenSSL. Per ricevere in diretta servono DSD-neo con supporto RTL-SDR e i permessi USB per la chiavetta.

Esegui `./build_deb.sh` su un sistema con Bash, Python 3 e `dpkg-deb`. Lo script genera in `build/deb/` un pacchetto `rescuetrack` per Debian 13 AMD64 e uno per Ubuntu 26.04 AMD64. Scegli il file della tua distribuzione. Esempio per Ubuntu 26.04:

```bash
sudo apt install ./build/deb/rescuetrack_0.2.0-3~ubuntu26.04.1_amd64.deb
```

### Build su Raspberry Pi OS

`./build_raspbian.sh [utente@host] [directory-di-output]` invia i sorgenti via SSH a una Raspberry Pi con Raspberry Pi OS 12 o 13, esegue la build sulla Pi e copia il `.deb` nella directory locale `build/deb/` se non ne indichi un’altra. L’host predefinito è `victor@172.16.10.10`. Sulla Pi servono Bash, Python 3, tar e dpkg. La build usa una directory temporanea e non richiede `sudo`. Per usare un file di configurazione SSH specifico, imposta `RESCUETRACK_SSH_CONFIG`.

La build per Raspberry Pi usa l’architettura della macchina remota (`arm64` o `armhf`). DSD-neo va installato separatamente per l’architettura della Pi. Da una copia dei sorgenti già sulla Pi puoi eseguire `./build_deb.sh --raspbian`.

Esempio per Raspberry Pi OS 13 ARM64:

```bash
./build_raspbian.sh victor@172.16.10.10
scp build/deb/rescuetrack_0.2.0-3~rpi13u1_arm64.deb victor@172.16.10.10:
ssh -t victor@172.16.10.10 'sudo apt install ./rescuetrack_0.2.0-3~rpi13u1_arm64.deb'
```

### Avvio manuale personale

```bash
rescuetrack --setup
rescuetrack
```

Il setup chiede indirizzo IP, porta, nome utente web e password. Per un nuovo profilo propone `recuetrack` come nome utente. I profili precedenti con una password salvata conservano il nome `admin` finché non ne scegli un altro. Premi Invio per usare i valori proposti o mantenere la password esistente. Durante la digitazione il terminale mostra un asterisco per carattere. Se la conferma differisce, il setup chiede di inserire nuovamente entrambe le password. Su loopback la password è facoltativa. Per indirizzi non locali è obbligatoria. La console è disponibile su [https://127.0.0.1:8080](https://127.0.0.1:8080) con le impostazioni predefinite. Premi `Ctrl+C` per fermare il server.

Il TOML personale è in `~/.config/rescuetrack/config.toml` e i dati in `~/RescueTrack/data/`. Il setup salva le impostazioni web nel file `config.web.json` accanto al TOML, con permessi `0600`. Puoi scegliere un TOML alternativo con `--config /percorso/config.toml`. I percorsi relativi nel TOML partono dalla cartella del file. `--bind`, `--port` e `--password-file` hanno precedenza per il singolo avvio.

### Installare la console in Chrome

Apri RescueTrack in Chrome con un certificato HTTPS riconosciuto come attendibile. Accedi alla console, fai clic nella pagina e attendi almeno 30 secondi. Quando Chrome propone l’installazione, fai clic sull’icona **Installa** nella barra degli indirizzi. Puoi avviare RescueTrack dal menu delle applicazioni del sistema e usarlo in una finestra dedicata. Per usare la console installata, il server RescueTrack deve essere in esecuzione e raggiungibile.

### Certificato HTTPS

Il setup genera con OpenSSL un certificato autofirmato valido per un anno. Anche l’avvio diretto lo genera se manca. Per `config.toml`, RescueTrack conserva il certificato in `config.tls/cert.pem` accanto al TOML, insieme alla chiave privata `key.pem` con permessi `0600`. Il browser segnala il certificato autofirmato finché non lo riconosce come attendibile. Il certificato copre `localhost`, gli indirizzi di loopback predefiniti e l’IP di bind se è un indirizzo specifico.

Per accedere con un nome DNS, imposta `web_hostname` nel TOML. RescueTrack accetta quel nome nelle richieste e lo include nel certificato autofirmato al momento della generazione. Con un bind su tutte le interfacce, usa il nome configurato per accedere da un altro computer. Per rinnovare il certificato autofirmato o aggiornare i nomi e gli IP che copre, ferma RescueTrack, sposta la directory `config.tls` e riavvia. I client dovranno riconoscere il nuovo certificato.

Per usare un certificato già firmato, aggiungi queste impostazioni al livello principale del TOML:

```toml
tls_cert_file = "/percorso/fullchain.pem"
tls_key_file = "/percorso/privkey.pem"
web_hostname = "rescuetrack.example.org"
```

Indica la catena PEM con il certificato del server per primo e una chiave PEM senza passphrase. I percorsi relativi partono dalla cartella del TOML. L’account che avvia RescueTrack deve poter leggere entrambi i file. Per il servizio di sistema, modifica `/var/lib/rescuetrack/config.toml` e verifica l’accesso per `_rescuetrack`. Riavvia RescueTrack dopo una modifica o un rinnovo.

### Installazione di DSD-neo da terminale

Durante `rescuetrack --setup`, scegli **i** per scaricare e installare l’AppImage ufficiale di DSD-neo 2.13.0 su Linux x86-64 o ARM64. Serve Internet per il download iniziale. Il setup verifica il checksum SHA-256 prima di installare il file nella cartella dati del profilo, sotto `data/decoder/`.

Se DSD-neo è già configurato e disponibile, premi Invio per mantenere il decoder e la configurazione del ricevitore. Scegli **i** per scaricare e reinstallare la versione gestita da RescueTrack, sulle architetture supportate.

Scegli **l** per usare un eseguibile già installato o un’AppImage locale. Il setup salva il percorso in `config.web.json` e lo usa per l’ascolto e per `rescuetrack devices`. Scegli **t** per usare il decoder indicato nel TOML. Con `sudo rescuetrack --setup` l’installazione viene eseguita dall’account `_rescuetrack` e il decoder è disponibile sia per il servizio sia per l’avvio manuale di sistema.

Alla prima configurazione o quando selezioni o reinstalli un decoder, il setup elenca le chiavette RTL-SDR rilevate. Digita l’indice da usare per provarne l’apertura con lo stesso account che eseguirà RescueTrack. Il test rilascia la chiavetta al termine e salva l’indice in `data/receiver.json` solo se l’apertura viene confermata. Se il decoder segnala accesso USB negato, il setup mostra come installare le regole udev e abilitare l’account tramite il gruppo `plugdev` su Debian e Raspberry Pi OS. Puoi poi ripetere la ricerca o saltare la prova e conservare l’indice precedente.

### Avvio di sistema

```bash
sudo rescuetrack --setup
```

Se `rescuetrack.service` è in esecuzione, il setup chiede il consenso per fermarlo prima di applicare modifiche. Se il profilo è aperto in primo piano, fermalo con `Ctrl+C` nel terminale del server, poi premi Invio nel setup per ricontrollare. Lo stesso controllo vale per i profili personali.

Al termine del setup, scegli `a` per avviare subito `rescuetrack.service` e abilitarlo al boot. Scegli `m` per lasciare il servizio fermo e disabilitarlo al boot, quindi usa la stessa configurazione in primo piano quando serve:

```bash
sudo -u _rescuetrack rescuetrack --config /var/lib/rescuetrack/config.toml
```

Il servizio usa l’account dedicato `_rescuetrack`. Al primo avvio genera il TOML in `/var/lib/rescuetrack/` se manca. Sessioni, GPX, mappe offline e cataloghi del servizio sono in `/var/lib/rescuetrack/data/`. Per cambiarne bind, porta o password riesegui il setup di sistema. Per leggere stato e log usa `systemctl status rescuetrack.service` e `journalctl -u rescuetrack.service`.

Alla prima installazione il pacchetto indica di eseguire `sudo rescuetrack --setup`. APT installa `librtlsdr0` con le regole udev, e il pacchetto aggiunge l’account `_rescuetrack` al gruppo `plugdev`. Su Ubuntu `librtlsdr0` è nel repository Universe. Se la chiavetta era già collegata, scollegala e ricollegala per applicare le regole. Se il servizio era già attivo durante l’aggiornamento, riavvialo con `sudo systemctl restart rescuetrack.service` quando puoi interrompere l’ascolto.

Se aggiorni da `rescuetrack-nox11`, APT rimuove il vecchio pacchetto. Il nuovo servizio usa gli stessi file in `/var/lib/rescuetrack/`. Riesegui `sudo rescuetrack --setup` per scegliere l’avvio e applica alla nuova unità eventuali override locali della precedente. Se aggiorni dalla vecchia console desktop, il profilo personale continua a leggere i file condivisi già presenti. Per le anagrafiche conservate solo nelle vecchie preferenze usa i CSV esportati da quella versione.

### Avvio dal sorgente

```bash
python3 -m venv .venv
.venv/bin/python main.py --setup
.venv/bin/python main.py
```

Per l’accesso remoto puoi mantenere il bind su loopback e usare un tunnel SSH. La console usa l’autenticazione Basic su HTTPS.

## Console web

La console web mostra le tracce e i waypoint della sessione attiva e gli ultimi 500 rapporti ricevuti nella sessione web. Seleziona un canale oppure scegli **Frequenza manuale** per impostarla in Hz. Il pulsante nella barra mostra **START** a ricevitore fermo e **STOP** durante l’ascolto. Per scegliere la frequenza iniziale, apri **Menu → Gestione canali**, scegli un’opzione in **Canale all’avvio** e premi **Salva**. **Frequenza da configurazione** usa `frequency_hz` del TOML. La preferenza è salvata nel profilo del server e la preselezione lascia il ricevitore fermo. DSD-neo e la chiavetta devono essere disponibili sul computer che avvia il server.

- **Aspetto.** Da **Menu → Aspetto** puoi scegliere il tema scuro o chiaro. Il browser ricorda la scelta.
- **Pannelli.** Trascina il separatore verticale tra l’elenco radio e la mappa per cambiare la larghezza dell’elenco. Trascina il separatore orizzontale sopra il log per ripartire l’altezza tra mappa e log. Seleziona un separatore con `Tab` e spostalo con le frecce. Il browser ricorda le proporzioni. Nelle finestre strette i pannelli si impilano e il separatore orizzontale resta disponibile.
- **Canali e anagrafica.** Da **Menu** apri **Gestione canali** o **Anagrafica ID** per importare ed esportare CSV. L’anteprima del CSV indica quali voci saranno aggiunte, aggiornate o rimosse. Premi **Salva** per applicarle. L’esportazione include le modifiche visibili nell’editor, anche quelle ancora da salvare. Il server salva i cataloghi in `catalog.json` nella cartella dati del TOML selezionato.
- **Log ed esportazioni.** Filtra per ID, operatore, tipo o testo. Usa **Colonne** per scegliere i campi della tabella. La selezione si applica subito e il browser la ricorda. **Ripristina predefinite** recupera la selezione iniziale. Per impostazione predefinita, ora GPS, velocità, direzione, quota, livello dBFS, SNR e RSSI sono nascosti. **Distanza da C2** mostra la distanza in linea d’aria in chilometri. **Azimut da C2** mostra la direzione iniziale dal C2 verso le coordinate del rapporto, in gradi in senso orario dal nord geografico. I valori sono disponibili dopo aver impostato la posizione di C2, per i rapporti con coordinate. **Esporta CSV** scarica le righe filtrate. Per scaricare traccia e waypoint di una radio, fai clic destro sul suo nome o premi **⋯**, poi scegli **Scarica GPX**. Da quel menu, **Modifica anagrafica ID…** apre la voce della radio e precompila l’ID se manca in anagrafica.
- **Sessioni.** Apri **Menu → Sessione di tracciamento**. **Salva sessione come…** scarica una copia `.rtsession`. A ricevitore fermo, puoi aprire una copia dal browser (fino a 64 MiB) oppure avviare una nuova sessione. La console chiede conferma per entrambe le operazioni e mostra l’esito nella barra superiore. In entrambi i casi RescueTrack conserva la sessione precedente se contiene posizioni. Un blocco limita l’accesso alla sessione attiva a un server alla volta.
- **Mappe offline.** Da **Menu → Gestione provider** scegli una fonte autorizzata per il download e, se necessario, imposta un URL XYZ dedicato. Inquadra la zona da zoom 12 in su, poi premi **Scarica mappa offline**. **Solo mappe locali** usa esclusivamente la cache del server. Il browser deve poter raggiungere il server RescueTrack anche quando la connessione a Internet è assente.

### Configurazione e ascolto

Installa o seleziona il decoder con `--setup`. A ricevitore fermo apri **Menu → Impostazioni ricevitore** per scegliere l’indice RTL-SDR, il guadagno e le correzioni PPM. Il guadagno a 0 passa alla modalità automatica. **Elenca ricevitori RTL-SDR** esegue la diagnostica di DSD-neo sul server. **Salva** applica i valori dal prossimo **START** e li conserva in `data/receiver.json`. Il TOML fornisce i valori iniziali prima del primo salvataggio. [Esempio TOML](config.example.toml)

Collega la chiavetta, libera il ricevitore da altri programmi come SDRTrunk e aggiungi la frequenza in **Menu → Gestione canali**. Seleziona il canale e premi **START**. Quando la radio invia una posizione, cerca il suo ID in **Radio e ID catturati**. Da **Anagrafica ID** puoi associare all’ID un nome, un colore e un’icona. Premi **STOP** per terminare l’acquisizione e salvare le ultime posizioni ricevute.

Ogni acquisizione conserva `positions.tsv` e `decoder.log` in una sottocartella di `data/raw/`. Al riavvio dell’ascolto, RescueTrack rilegge i log precedenti per recuperare i punti mancanti.

In **Anagrafica ID** puoi cercare per nome o ID ed espandere la scheda da modificare. **Esporta elenco corrente** include tutte le voci dell’editor e le modifiche in corso. **Importa CSV…** mostra l’anteprima dell’elenco sostitutivo. Premi **Applica all’elenco** per modificare la bozza e **Salva** per aggiornare il catalogo. Nei dialoghi di modifica, **Annulla** ed `Esc` chiedono conferma se ci sono modifiche da salvare.

I CSV di **Anagrafica ID** e **Gestione canali** sono in UTF-8 e riportano le intestazioni nella prima riga. L’esportazione usa il punto e virgola. L’importazione accetta anche la virgola come separatore.

Se un’altra scheda modifica lo stesso catalogo mentre lo stai editando, il salvataggio segnala il conflitto. Riapri la finestra per partire dai dati aggiornati. Ogni canale deve avere una frequenza diversa. I duplicati sono segnalati accanto alle voci durante la modifica e con il numero di riga durante l’importazione CSV. Se un catalogo esistente contiene frequenze duplicate, correggile prima di salvarlo.

- Anagrafica ID — `radio_id;name;notes;icon;color`. Le icone ammesse sono `Radio`, `Squadra`, `Veicolo` e `Base`. Il colore usa il formato `#RRGGBB`.
- Gestione canali — `name;frequency_hz;notes`. La frequenza è un numero intero in Hz.

### Mappe online e offline

La mappa usa Leaflet incluso nell'applicazione. Le tracce e i waypoint si formano dagli eventi della sessione. Il popup del marker mostra latitudine e longitudine in gradi decimali. Il popup e l’elenco radio mostrano anche ora locale e anzianità dell’ultima posizione. L’anzianità si aggiorna anche mentre l’acquisizione è ferma. Le posizioni, le tracce e i waypoint rimangono in memoria quando si cambia provider.

In **Radio e ID catturati**, espandi una radio per inquadrare l’ultima posizione, scaricare il GPX o aprire il ramo **Waypoint ricevuti**. Il ramo mostra data, ora locale e coordinate di ogni waypoint, dal più recente. Seleziona un waypoint per centrare la mappa e aprirne il popup. I rami aperti restano espansi quando arrivano nuovi dati.

Il selettore offre inizialmente OpenStreetMap, OpenTopoMap e FreeMap. In **Menu → Gestione provider** puoi aggiungere, modificare, rimuovere o ripristinare i provider. Imposta nome, attribuzione, zoom massimo e URL XYZ con `{z}`, `{x}` e `{y}`. Abilita il download offline solo se la fonte lo permette. Se lasci vuoto l’URL dedicato al download, RescueTrack usa l’URL online. Ogni URL nella tabella TOML `[offline_tile_urls]` imposta la fonte dedicata e abilita il download offline per il provider predefinito corrispondente. Dal primo salvataggio la console usa il catalogo in `data/providers.json`. **Ripristina provider predefiniti** ripropone i provider iniziali con le impostazioni del TOML.

Nella colonna sinistra, **Tracce GPX e waypoint** elenca i livelli importati. **Carica GPX…** apre tracce, rotte e waypoint da file fino a 8 MiB. Puoi nascondere, inquadrare o rimuovere ogni livello. I livelli importati restano disponibili fino al ricaricamento della pagina e sono indipendenti dalla sessione e dalle sue esportazioni.

Lo stesso pannello include i waypoint fissi **Ricevitore** e **C2** (Centro di Comando e Controllo). Per entrambi, apri **⋯** e scegli **Imposta posizione…**. Inserisci le coordinate in gradi decimali oppure incolla una coppia come `45.0701, 7.6821` o `45,0701; 7,6821`. Usa **Mostra anteprima sulla mappa** per controllare il punto prima di salvare. I waypoint sono salvati in questo browser. Puoi nasconderli con la casella di spunta oppure usare **Inquadra** nel menu **⋯**.

Per preparare una zona, seleziona la mappa, inquadra l’area da **zoom 12** in su e premi **Scarica mappa offline**. Il pulsante salva i tasselli visibili al livello corrente, entro il dettaglio disponibile dalla fonte. Scarica i tasselli mancanti, illeggibili o più vecchi di 30 giorni. Al termine compare «Mappa pronta offline». Prima di uscire sul campo attiva **Solo mappe locali** e verifica l’area ai livelli di zoom che userai. In questa modalità la cartografia usa solo i tasselli salvati e segnala le aree scoperte. La scelta resta attiva nello stesso browser dopo il riavvio del server. **Vai alla vista offline** torna all’ultima inquadratura scaricata per il provider selezionato. In modalità online, il provider riceve richieste per i tasselli mancanti, da cui può ricavare l’area inquadrata.

Con la configurazione predefinita i tasselli sono in `~/RescueTrack/data/maps`. Se cambi l’URL di download, la nuova fonte usa una cache separata. Le mappe salvate dalle versioni precedenti all’anagrafica richiedono un nuovo download.

### Log delle comunicazioni e GPX

Le righe degli SMS sono evidenziate in ambra. Una busta accanto all’ID della radio segnala gli SMS da leggere, anche se la radio non ha ancora una posizione o i filtri nascondono il messaggio. Clicca sulla riga o attiva il pulsante **SMS · Da leggere** da tastiera per confermare la lettura di quel messaggio. La busta scompare quando hai confermato tutti gli SMS di quella radio presenti nel log. Il browser conserva le conferme anche quando ricarichi la pagina.

![Log della console web con filtri, scelta delle colonne, esportazione CSV ed eventi GPS simulati](docs/screenshots/log.png)

La tabella delle comunicazioni mostra anche i rapporti senza coordinate utilizzabili. **Esporta CSV** salva le righe filtrate in UTF-8 con la virgola come separatore. Il file include tutti i campi del log del server, anche quelli nascosti nella tabella. **Distanza da C2** e **Azimut da C2** sono calcolati nel browser e visibili solo nella tabella.

**Menu → Log del decoder** mostra gli ultimi 64 KiB dell’acquisizione in corso o dell’ultima disponibile. La vista si aggiorna mentre è aperta. I log diagnostici completi si trovano nei file `decoder.log` sul server.

Il GPS ricevuto in un pacchetto dati NMEA/LOCN, come quello del tasto dedicato, crea un waypoint. Più pacchetti con lo stesso ID radio, ora GPS e coordinate danno un solo waypoint. Sulla mappa e nel GPX esportato dalla sessione, la traccia di ogni radio collega le posizioni PTT e i waypoint in ordine cronologico. Posizioni con la stessa ora e le stesse coordinate contano una volta nella traccia. Nell’archivio GPX automatico, i rapporti LOCN sono salvati come waypoint e il GPS incorporato nella voce come punti traccia. Il riconoscimento dei pacchetti LOCN usa il log diagnostico della stessa acquisizione. La console mostra anche gli SMS DMR Short Data UTF-16LE riconosciuti e crea un waypoint se il testo contiene una coppia di coordinate valida e univoca.

Durante l'ascolto, un possibile LOCN resta in attesa del riscontro nel log diagnostico. Alla chiusura, le posizioni rimaste senza riscontro vengono salvate in traccia. Rileggendo i log, RescueTrack corregge anche i rapporti LOCN già salvati in traccia e conserva i punti vocali coincidenti riconosciuti nella stessa acquisizione o in un’altra acquisizione.

La rilettura di `decoder.log` recupera anche i waypoint degli SMS. Le nuove acquisizioni salvano la data UTC di inizio accanto al log per ricostruire gli orari dei messaggi. Per i log precedenti, la data è stimata a partire dall’ultima modifica del file.

### Sessioni di tracciamento

Una sessione raccoglie le tracce e i waypoint ricevuti da tutte le radio. **STOP** interrompe la ricezione e **START** la riprende nella stessa sessione.

- **Menu → Sessione di tracciamento → Salva sessione come…** esporta una copia `.rtsession` che puoi riaprire in seguito.
- **Nuova sessione** azzera la mappa e **Apri sessione…** carica una copia salvata. Entrambe le operazioni richiedono il ricevitore fermo. Se la sessione corrente contiene punti, la console la conserva prima in un file datato. Il log delle comunicazioni resta disponibile fino al riavvio del server, entro il limite di 500 rapporti.
- Ogni punto valido viene salvato automaticamente prima della visualizzazione. Al prossimo avvio, anche dopo un crash, la console ricostruisce marker e tracce dai punti già registrati nella sessione attiva.

La sessione attiva e le copie datate si trovano in `~/RescueTrack/data/sessions/` con la configurazione predefinita. Con `--config` alternativo si trovano in `data/sessions/` accanto al TOML. Su Linux la console riserva la cartella delle sessioni e il database attivo al proprietario. I permessi della sessione attiva vengono corretti alla riapertura.

Il file `.rtsession` è una copia del database SQLite. Contiene punti GPS, waypoint e il registro di recupero delle acquisizioni, che conserva i percorsi assoluti dei file `positions.tsv` sul server e gli offset in byte già elaborati. Quando apri una copia dalla console, RescueTrack carica soltanto i punti GPS e i waypoint. I rapporti diagnostici rimangono nei log del decoder. L’archivio GPX per radio continua a essere aggiornato durante la ricezione.

| Cosa vuoi conservare | Dove trovarlo |
| --- | --- |
| Eventi visibili nel log della console | **Esporta CSV** nel pannello del log |
| Posizioni e diagnostica originali del decoder | `data/raw/`, in una cartella per acquisizione |
| Archivio GPS per radio | `~/RescueTrack/data/<ID>/<ID>.gpx` per il profilo personale predefinito, `data/gpx/<ID>/<ID>.gpx` accanto a un TOML alternativo e `/var/lib/rescuetrack/data/gpx/<ID>/<ID>.gpx` per il servizio di sistema. L’impostazione `gpx_dir` del TOML ha precedenza. |
| Una copia riapribile della sessione GPS | **Menu → Sessione di tracciamento → Salva sessione come…** |

## Comandi da terminale

Usa i sottocomandi di `rescuetrack` per diagnosticare il ricevitore o automatizzare la conversione di file già registrati. L’ascolto live, la gestione delle sessioni e la configurazione operativa si svolgono nella console.

- `rescuetrack devices` elenca le chiavette RTL-SDR tramite il decoder scelto nel setup o indicato nel TOML. Se il decoder richiede una prova di apertura per elencarle, il comando usa le impostazioni del ricevitore salvate nel profilo. Ferma l’ascolto prima di eseguirlo.
- `rescuetrack import-log positions.tsv` importa nell’archivio GPX un log prodotto da DSD-neo con `-L`. Usa `--output CARTELLA` per scrivere altrove e `--timezone Europe/Rome` per un log registrato in ora locale. Il fuso predefinito è UTC. Le ore ambigue o inesistenti durante il cambio dell’ora vengono scartate.
- `rescuetrack --help` mostra la sintassi. `rescuetrack --version` mostra la versione installata.

Inserisci `--config` prima del sottocomando. Dopo aver aggiornato un’installazione precedente, usa `rescuetrack` per aprire la console e avviare l’ascolto.

## Test automatici

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python main.py import-log tests/fixtures/dsd-neo-positions.tsv --output data/test-gpx
```

La fixture è sintetica.

## Licenza

RescueTrack è software open source distribuito con licenza GNU General Public License, versione 3 (GPL-3.0-only). [Testo della licenza](LICENSE)

Leaflet è incluso con la propria licenza BSD a 2 clausole. [Licenza di Leaflet](src/rescuetrack/web_assets/LEAFLET-LICENSE)
