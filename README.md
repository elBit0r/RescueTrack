# RescueTrack

RescueTrack nasce per offrire un modo semplice di **seguire le radio DMR su una mappa** e **salvare un log delle comunicazioni ricevute**. La console riunisce nel browser le ultime posizioni, i percorsi delle radio e gli eventi decodificati. Puoi filtrare il log ed esportarlo in CSV, oppure esportare percorsi e waypoint in GPX.

Il server può funzionare su un computer senza ambiente grafico. La console si apre via HTTPS nel browser e si può installare come app in Chrome. La console web ha sostituito l’applicazione desktop a partire dalla versione 0.2.0.

![Console web di RescueTrack con elenco radio, tracce, waypoint e log delle comunicazioni](docs/screenshots/console.png)

*Console web con due radio simulate, su una griglia cartografica dimostrativa.*

## Stato del progetto

La versione applicativa corrente è **0.2.10** e il pacchetto usa la revisione **0.2.10-1**. La console salva come waypoint anche i rapporti GPS su UDP compresso della Hytera HP785G.

- **Verificato con apparati reali.** Le prove di ricezione GPS con radio Hytera **PD765G** e **HP785G** hanno incluso l’ascolto su canale diretto e via ripetitore. Nella prova via ripetitore, RescueTrack 0.2.8 ha salvato i waypoint GPS automatici di due PD765G e due HP785G. Su canale diretto i risultati sono stati confrontati con SDRTrunk. Con una RTL-SDR Blog V4 e DSD-neo 2.13.0 sono stati verificati anche registrazione, riproduzione ed esportazione di quattro chiamate DMR.
- **Verificato in ambiente di prova.** Le prove documentate con dati sintetici o decoder simulato coprono il riuso della cartografia offline, il recupero del ricevitore e la scadenza dei WAV. Le schermate di questo README sono state acquisite in Chromium con un profilo temporaneo e dati sintetici.
- **Da verificare.** Flussi operativi rimanenti con decoder reale, comportamento dopo lo scollegamento della RTL-SDR e prove di installazione, aggiornamento e servizio su VM pulite Debian 13 e Ubuntu 26.04. [Stato delle prove e attività aperte](TASKS.md)

## Come funziona

1. **Ricezione.** Una chiavetta RTL-SDR ascolta passivamente un canale DMR alla volta. DSD-neo decodifica i rapporti ricevuti e RescueTrack legge il log delle posizioni e l’output diagnostico del decoder.
2. **Tracciamento.** RescueTrack associa ogni posizione valida all’ID della radio e aggiorna la mappa Leaflet. La traccia della sessione collega in ordine cronologico le posizioni ricevute via PTT e i waypoint, inclusi quelli dei rapporti dati NMEA/LOCN. Il marker e l’elenco radio mostrano l’ora e l’anzianità dell’ultima posizione.
3. **Registrazione.** La tabella mostra gli eventi decodificati, compresi quelli senza posizione valida. Le posizioni vengono salvate nella sessione attiva e nell’archivio GPX per radio. Per conservare una copia leggibile del log della console, usa **Esporta CSV**.

## Installazione e avvio

Linux è la piattaforma di riferimento. Serve Python 3.11 o successivo. Per generare il certificato HTTPS autofirmato serve OpenSSL. Per ricevere in diretta servono DSD-neo con supporto RTL-SDR e i permessi USB per la chiavetta.

Esegui `./build_deb.sh` su un sistema con Bash, Python 3, `dpkg-deb`, `dpkg-parsechangelog` (pacchetto `dpkg-dev`) e `gzip`. Lo script genera in `build/deb/` un pacchetto `rescuetrack` per Debian 13 AMD64 e uno per Ubuntu 26.04 AMD64. La versione di base e il manutentore provengono dalla prima voce di `packaging/debian/changelog`. Quando aggiorni la versione applicativa, aggiungi nel changelog una voce con la nuova versione e la revisione Debian. Scegli il file della tua distribuzione.

```bash
sudo apt install ./build/deb/rescuetrack_0.2.10-1~ubuntu26.04.1_amd64.deb
```

### Build su Raspberry Pi OS

`./build_raspbian.sh utente@host [directory-di-output]` invia i sorgenti via SSH a una Raspberry Pi con Raspberry Pi OS 12 o 13, esegue la build sulla Pi e copia il `.deb` nella directory locale `build/deb/` se non ne indichi un’altra. Indica sempre la destinazione SSH. Sulla Pi servono Bash, Python 3, `tar`, `dpkg`, `dpkg-dev` e `gzip`. La build usa una directory temporanea e non richiede `sudo`. Per usare un file di configurazione SSH specifico, imposta `RESCUETRACK_SSH_CONFIG`.

La build per Raspberry Pi usa l’architettura della macchina remota (`arm64` o `armhf`). Su ARM64 il setup può scaricare DSD-neo. Su ARMHF serve un eseguibile locale compatibile. Da una copia dei sorgenti già sulla Pi puoi eseguire `./build_deb.sh --raspbian`. Su un altro host puoi generare lo stesso pacchetto con `./build_deb.sh --raspbian-target 13 arm64`, scegliendo `12` o `13` e `arm64` o `armhf`.

Esempio per Raspberry Pi OS 13 ARM64:

```bash
./build_raspbian.sh utente@raspberrypi.local
scp build/deb/rescuetrack_0.2.10-1~rpi13u1_arm64.deb utente@raspberrypi.local:
ssh -t utente@raspberrypi.local 'sudo apt install ./rescuetrack_0.2.10-1~rpi13u1_arm64.deb'
```

### Avvio manuale personale

```bash
rescuetrack --setup
rescuetrack
```

Il setup chiede indirizzo IP e porta. Per un nuovo profilo crea l’account amministratore `admin` e chiede una password obbligatoria anche su loopback. Durante la digitazione il terminale mostra un asterisco per carattere e chiede di confermare la password. La console è disponibile su [https://127.0.0.1:8080](https://127.0.0.1:8080) con le impostazioni predefinite. Premi `Ctrl+C` per fermare il server.

Il TOML personale è in `~/.config/rescuetrack/config.toml` e i dati in `~/RescueTrack/data/`. Il setup salva le impostazioni web in `config.web.json` e gli account in `config.users.sqlite3`, accanto al TOML e con permessi `0600`. L’archivio conserva solo gli hash delle password, protetti con PBKDF2-HMAC-SHA256, 600.000 iterazioni e un sale casuale. Puoi scegliere un TOML alternativo con `--config /percorso/config.toml`. I percorsi relativi nel TOML partono dalla cartella del file. `--bind` e `--port` hanno precedenza per il singolo avvio.

Al primo avvio ordinario o al setup di un profilo precedente, RescueTrack importa le credenziali salvate come account amministratore e le rimuove da `config.web.json`. Il nome rimane quello già configurato, incluso `recuetrack` dove presente. I profili senza credenziali salvate possono aprire la console su loopback con i permessi di un utente normale fino al setup. `--password-file` resta disponibile per gli avvii di profili privi di archivio utenti. Per passare alla gestione multiutente, esegui il setup.

### Gestione utenti

Da **Menu → Gestione utenti**, un amministratore può consultare gli account, crearli, modificare il ruolo, reimpostare la password o eliminarli. RescueTrack protegge l’ultimo amministratore dall’eliminazione e dal declassamento. Le modifiche valgono senza riavvio e, dalla richiesta successiva, le credenziali di un account eliminato o con password reimpostata sono rifiutate.

Entrambi i ruoli possono scegliere una frequenza di ascolto manuale o un canale esistente e avviare o fermare il ricevitore condiviso. Solo gli amministratori possono modificare i canali salvati, il canale di avvio e l’anagrafica ID, oltre a gestire gli account.

Dopo cinque tentativi falliti dallo stesso IP, la console impone una pausa di un secondo. Ogni ulteriore fallimento raddoppia la pausa fino a 60 secondi. Durante la pausa risponde con HTTP 429 e indica l’attesa in `Retry-After`. Un accesso riuscito o cinque minuti senza nuovi fallimenti azzerano il conteggio. Il limite usa l’IP della connessione HTTPS, quindi i client che arrivano dallo stesso IP condividono il conteggio.

Il server scrive su stderr l’indirizzo di avvio e i messaggi operativi a partire dal livello `INFO`. Quando riceve credenziali web non valide, registra un `WARNING` con l’IP del client. Con `rescuetrack.service` questi messaggi sono consultabili con `journalctl -u rescuetrack.service`.

### Installare la console in Chrome, Chromium o Brave

Apri RescueTrack in una finestra normale del browser e accedi alla console. Se compare l’icona **Installa** nella barra degli indirizzi, fai clic su di essa. Puoi anche aprire il menu del browser e cercare **Installa RescueTrack** o **Installa pagina come app** nella sezione **Salva e condividi**. Le etichette possono variare con la versione del browser.

Se apri la console tramite un IP di rete o un nome DNS e il browser mostra un avviso sul certificato, usa un [certificato HTTPS](#certificato-https) attendibile sul computer da cui ti colleghi e valido per l’indirizzo che digiti. Superare l’avviso può consentire l’accesso alla console, ma Chromium può ancora bloccare l’installazione. Se usi il browser sul computer che esegue RescueTrack, puoi aprire la console all’indirizzo locale configurato, per impostazione predefinita `https://127.0.0.1:8080`.

Puoi avviare RescueTrack dal menu delle applicazioni del sistema e usarlo in una finestra dedicata. Il server RescueTrack deve essere in esecuzione e raggiungibile.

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

DSD-neo con supporto RTL-SDR è un requisito per la ricezione in diretta. Il pacchetto `.deb` installa RescueTrack e le sue dipendenze di sistema. Configura il decoder esterno durante il setup prima di avviare l’ascolto.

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

Il servizio usa l’account dedicato `_rescuetrack`. Al primo avvio genera il TOML in `/var/lib/rescuetrack/` se manca. Sessioni, GPX, mappe offline e cataloghi del servizio sono in `/var/lib/rescuetrack/data/`. Per cambiarne bind o porta riesegui il setup di sistema. Per reimpostare una password dal terminale usa `sudo -u _rescuetrack rescuetrack --config /var/lib/rescuetrack/config.toml users passwd NOME`. Per leggere stato e log usa `systemctl status rescuetrack.service` e `journalctl -u rescuetrack.service`.

Alla prima installazione il pacchetto indica di eseguire `sudo rescuetrack --setup`. APT installa `udev` e `librtlsdr0` con le regole USB. Su AMD64 e ARM64 installa anche `libxcb1`, richiesta dall’AppImage di DSD-neo. Il pacchetto aggiunge l’account `_rescuetrack` al gruppo `plugdev`. Su Ubuntu `librtlsdr0` è nel repository Universe. Se la chiavetta era già collegata, scollegala e ricollegala per applicare le regole. Se il servizio era già attivo durante l’aggiornamento, riavvialo con `sudo systemctl restart rescuetrack.service` quando puoi interrompere l’ascolto.

Il watchdog di systemd riavvia il servizio se il ciclo del server web smette di inviare notifiche per 30 secondi. Il server continua a inviarle durante il recupero del decoder. Per monitorare anche lo stato del ricevitore, interroga `GET /healthz` via HTTPS con le credenziali della console, se configurate. La risposta JSON contiene `ok` e `receiver`. Restituisce HTTP 200 quando il ricevitore è in ascolto (`active`) o a riposo (`stopped`) e HTTP 503 durante avvio, recupero, arresto in corso o errore.

Se aggiorni da `rescuetrack-nox11`, APT rimuove il vecchio pacchetto. Il nuovo servizio usa gli stessi file in `/var/lib/rescuetrack/`. Riesegui `sudo rescuetrack --setup` per scegliere l’avvio e applica alla nuova unità eventuali override locali della precedente. Se aggiorni dalla vecchia console desktop, il profilo personale continua a leggere i file condivisi già presenti. Per le anagrafiche conservate solo nelle vecchie preferenze usa i CSV esportati da quella versione.

### Avvio dal sorgente

```bash
python3 -m venv .venv
.venv/bin/python main.py --setup
.venv/bin/python main.py
```

Per l’accesso remoto puoi mantenere il bind su loopback e usare un tunnel SSH. La console usa una pagina di accesso su HTTPS. I client da terminale possono usare HTTP Basic per chiamare le API.

## Console web

La barra della console mostra il nome utente collegato. Premi **Esci** per terminare la sessione del browser e tornare alla schermata **Accedi**, dove puoi inserire un altro account. Le schede dello stesso profilo browser condividono la sessione. Quando cambi account, le schede aperte si ricaricano al successivo aggiornamento e le modifiche in bozza vanno reinserite. La sessione termina anche dopo 12 ore, al riavvio del server o quando l’account viene eliminato o la password viene reimpostata.

La console web mostra le tracce e i waypoint della sessione attiva e gli ultimi 500 rapporti ricevuti nella sessione web. Seleziona un canale oppure scegli **Frequenza manuale** per impostarla in Hz. Il pulsante nella barra mostra **START** a ricevitore fermo e **STOP** durante l’ascolto. Per scegliere la frequenza iniziale, apri **Menu → Gestione canali**, scegli un’opzione in **Canale all’avvio** e premi **Salva**. **Frequenza da configurazione** usa `frequency_hz` del TOML. Per iniziare l’acquisizione a ogni avvio del server, spunta **Metti in ascolto il ricevitore all’avvio del server** e premi **Salva**. L’opzione è disattivata per impostazione predefinita e si applica al prossimo avvio del server. Servono un canale selezionato o una frequenza nel TOML, DSD-neo e una chiavetta RTL-SDR disponibile sul computer che esegue il server. Se l’avvio dell’ascolto fallisce, la console resta accessibile e mostra l’errore.

- **Aspetto.** Da **Menu → Aspetto** puoi scegliere il tema scuro o chiaro. Il browser ricorda la scelta.
- **About.** Da **Menu → About** trovi la versione di RescueTrack, la licenza GPL-3.0-only, il nome, l’email e il sito web dell’autore.
- **Registro accessi.** L’icona accanto all’orologio mostra quanti profili browser stanno aggiornando la console. Più schede dello stesso profilo contano come un client. Con **Esci** il client esce subito dal conteggio, altrimenti scompare dopo 60 secondi senza aggiornamenti. Apri l’icona per vedere gli IP dei client online e consultare lo storico con data, ora, utente e IP rilevato dal server. Gli accessi autenticati riportano il nome dell’account. Su loopback senza password compare **Accesso locale**. Lo storico è salvato in `web-access.sqlite3` nella cartella dati e resta disponibile dopo il riavvio.
- **Suggerimenti al passaggio del mouse.** Sulla mappa, passa sopra CCR, Ricevitore, una radio o un waypoint GPX per identificarli. Nel log, i suggerimenti spiegano le misure da CCR e l’azione sugli SMS da leggere. Sono disponibili anche sui menu **⋯**, sul comando di esportazione della sessione e su **Scarica mappa offline** quando il download è disabilitato.
- **Pannelli.** Trascina il separatore verticale tra l’elenco radio e la mappa per cambiare la larghezza dell’elenco. Trascina il separatore orizzontale sopra il log per ripartire l’altezza tra mappa e log. Seleziona un separatore con `Tab` e spostalo con le frecce. Il browser ricorda le proporzioni. Su smartphone apri lo stesso indirizzo HTTPS e usa la barra in basso per passare tra **Mappa**, **Radio** e **Log**. La mappa si apre per prima. Usa **Inquadra tutte** per vedere le radio visibili, **Copia coordinate** e un tocco sulla mappa per scegliere un punto, oppure **Cartografia** per aprire i comandi delle mappe offline. In **Radio**, espandi una voce e tocca **Mostra sulla mappa** per aprire il marker. In **Log**, tocca una scheda per leggere testo e coordinate o riprodurre l’audio quando disponibile. **Filtri** apre i campi di ricerca. Tocca **Ricevitore** per mostrare canale e comandi. Su smartphone **STOP** chiede conferma.
- **Canali e anagrafica.** Da **Menu** apri **Gestione canali** o **Anagrafica ID** per importare ed esportare CSV. L’anteprima del CSV indica quali voci saranno aggiunte, aggiornate o rimosse. Premi **Salva** per applicarle. L’esportazione include le modifiche visibili nell’editor, anche quelle ancora da salvare. Il server salva i cataloghi in `catalog.json` nella cartella dati del TOML selezionato.
- **Log ed esportazioni.** Filtra per ID mittente, operatore, tipo o testo. Le righe **Voce** e **SMS** mostrano l’ora di ricezione, l’ID di chi ha trasmesso e il **Destinatario** quando decodificato, per esempio `Gruppo 91` o `Radio 2135`. **Cerca** trova anche i destinatari. Usa **Colonne** per scegliere i campi della tabella. La selezione si applica subito e il browser la ricorda. **Ripristina predefinite** recupera la selezione iniziale. Per impostazione predefinita, ora GPS, velocità, direzione, quota, livello dBFS, SNR, RSSI e slot sono nascosti. **Distanza da CCR** mostra la distanza in linea d’aria in chilometri. **Azimut da CCR** mostra la direzione iniziale dal CCR verso le coordinate del rapporto, in gradi in senso orario dal nord geografico. I valori sono disponibili dopo aver impostato la posizione di CCR, per i rapporti con coordinate. **Esporta CSV** scarica le righe filtrate. Per scaricare traccia e waypoint di una radio, fai clic destro sul suo nome o premi **⋯**, poi scegli **Scarica GPX**. Da quel menu, **Modifica anagrafica ID…** apre la voce della radio e precompila l’ID se manca in anagrafica.
- **Sessioni.** Apri **Menu → Sessione di tracciamento** per creare o esportare una sessione. Puoi cambiare sessione durante l’ascolto.
- **Mappe offline.** Da **Menu → Gestione provider** scegli una fonte autorizzata per il download e, se necessario, imposta un URL XYZ dedicato. Inquadra la zona da zoom 12 in su, poi premi **Scarica mappa offline**. **Solo mappe locali** usa esclusivamente la cache del server. Il browser deve poter raggiungere il server RescueTrack anche quando la connessione a Internet è assente.

### Configurazione e ascolto

Dopo **START** o l’avvio automatico dell’ascolto, RescueTrack rilancia DSD-neo se termina o se non rileva un `Sync` entro il tempo configurato. La console indica il motivo e il ritardo del prossimo tentativo. L’attesa parte da 1 secondo, raddoppia fino a 60 secondi e torna a 1 secondo dopo almeno 10 minuti continuativi in ascolto. **STOP** annulla anche un tentativo in attesa.

Nel TOML, `sync_timeout_minutes` imposta la soglia di silenzio. Il valore predefinito è 5 minuti a partire dall’apertura della RTL-SDR o dall’ultimo `Sync` valido. Anche un canale senza traffico può superare la soglia. Imposta un intervallo più lungo o usa `0` per disabilitare il controllo del silenzio. Il recupero dopo l’uscita del decoder resta attivo.

Se il ricevitore è fermo, una fascia ambra sotto i comandi mostra **Ricevitore non in ascolto**. La fascia segnala anche l’avvio e l’arresto in corso. Quando il ricevitore è pronto, nella barra compare **In ascolto** in verde. Gli errori del ricevitore appaiono in rosso con il dettaglio disponibile. Se la console perde il collegamento al server, mostra **Stato del ricevitore non disponibile**.

Installa o seleziona il decoder con `--setup`. A ricevitore fermo apri **Menu → Impostazioni ricevitore** per scegliere l’indice RTL-SDR, il guadagno e le correzioni PPM. Il guadagno a 0 passa alla modalità automatica. **Elenca ricevitori RTL-SDR** esegue la diagnostica di DSD-neo sul server. **Salva** applica i valori dal prossimo **START** e li conserva in `data/receiver.json`. Il TOML fornisce i valori iniziali prima del primo salvataggio. [Esempio TOML](config.example.toml)

Collega la chiavetta, libera il ricevitore da altri programmi come SDRTrunk e aggiungi la frequenza in **Menu → Gestione canali**. Seleziona il canale e premi **START**. Quando la radio invia una posizione, cerca il suo ID in **Radio e ID catturati**. Da **Anagrafica ID** puoi associare all’ID un nome, un colore e un’icona. Premi **STOP** per terminare l’acquisizione e salvare le ultime posizioni ricevute.

Ogni acquisizione conserva `positions.tsv` e `decoder.log` in una sottocartella di `data/raw/`. Al riavvio dell’ascolto, RescueTrack recupera le catture precedenti senza un checkpoint valido. Questo include le catture delle versioni precedenti alla prima rilettura e quelle lasciate aperte da un arresto imprevisto. Dopo il salvataggio dei dati di sessione e dei GPX, registra gli offset finali della cattura e salta i log invariati ai riavvii successivi.

Nel TOML puoi impostare `decoder_retention_days` per i log diagnostici, `audio_retention_days` per i WAV e `capture_retention_mib` come tetto complessivo per i due tipi di file. Ogni opzione vale `0` per impostazione predefinita, che lascia disattivato il relativo limite. Alla fine di un tentativo di ascolto RescueTrack applica i limiti alle catture precedenti già consolidate. Elimina prima i file scaduti in base alla data di modifica e poi i più vecchi fino a rientrare nel tetto, se configurato. La cattura in corso, i TSV, i GPX e le comunicazioni restano conservati. Una cattura appena terminata diventa idonea alla pulizia dopo il recupero al successivo START. Il tetto riguarda i file idonei alla pulizia e lo spazio occupato dalla cattura in corso può crescere oltre quel valore.

#### Ricezione DMR debole o intermittente

1. Controlla in **Menu → Log del decoder** la frequenza effettiva nella riga `Freq=` e confrontala con quella su cui la radio trasmette SMS e GPS. Su un canale diretto usa la frequenza di trasmissione della radio. Se usi un ripetitore, verifica se i pacchetti cercati sono ritrasmessi sulla sua uscita.
2. Se compaiono avvisi `RF Level HOT` o `CLIP`, ferma l’ascolto, imposta un guadagno manuale e riavvia. Con RTL-SDR Blog V4, nella prova a 169,800 MHz, 9 dB richiesti (8,7 dB effettivi) hanno permesso di decodificare posizioni dopo gli avvisi di picco con il guadagno automatico. Usa questo valore come punto di partenza e confronta i risultati con più invii uguali, modificando un solo parametro per volta.
3. Durante gli invii cerca le righe `Sync:` relative al DMR. Se mancano, confronta lo stesso canale con SDRTrunk, usando la stessa chiavetta e antenna e fermando RescueTrack per liberare il dispositivo. Se DSD-neo stampa già l’SMS o il rapporto GPS ma la console non lo mostra, conserva il log di quell’acquisizione e, per il GPS, anche `positions.tsv`.

Gli avvisi RF misurano il livello complessivo all’ingresso della chiavetta. Un picco alto può dipendere anche da segnali su altre frequenze. [Riferimento DSD-neo 2.13.0](https://github.com/arancormonk/dsd-neo/blob/v2.13.0/docs/cli.md)

In **Anagrafica ID** puoi cercare per nome o ID ed espandere la scheda da modificare. **Esporta elenco corrente** include tutte le voci dell’editor e le modifiche in corso. **Importa CSV…** mostra l’anteprima dell’elenco sostitutivo. Premi **Applica all’elenco** per modificare la bozza e **Salva** per aggiornare il catalogo. Nei dialoghi di modifica, **Annulla** ed `Esc` chiedono conferma se ci sono modifiche da salvare.

I CSV di **Anagrafica ID** e **Gestione canali** sono in UTF-8 e riportano le intestazioni nella prima riga. L’esportazione usa il punto e virgola. L’importazione accetta anche la virgola come separatore.

Se un’altra scheda modifica lo stesso catalogo mentre lo stai editando, il salvataggio segnala il conflitto. Riapri la finestra per partire dai dati aggiornati. Ogni canale deve avere una frequenza diversa. I duplicati sono segnalati accanto alle voci durante la modifica e con il numero di riga durante l’importazione CSV. Se un catalogo esistente contiene frequenze duplicate, correggile prima di salvarlo.

- Anagrafica ID — `radio_id;name;notes;icon;color`. Le icone ammesse sono `Radio`, `Squadra`, `Veicolo` e `Base`. Il colore usa il formato `#RRGGBB`.
- Gestione canali — `name;frequency_hz;notes`. La frequenza è un numero intero in Hz.

### Mappe online e offline

La mappa usa Leaflet incluso nell'applicazione. Le tracce e i waypoint si formano dagli eventi della sessione. Il popup del marker mostra latitudine e longitudine in gradi decimali. Il popup e l’elenco radio mostrano anche ora locale e anzianità dell’ultima posizione. L’anzianità si aggiorna anche mentre l’acquisizione è ferma. Le posizioni, le tracce e i waypoint rimangono in memoria quando si cambia provider.

Nel pannello **Radio e ID catturati**, **Ordina per** propone **ID radio** (ordine numerico crescente), **Ultima attività** (ricezione più recente, comprese chiamate e SMS senza GPS) e **Ultima posizione** (posizione più recente, con le radio senza coordinate in fondo). A parità di orario vale l’ordine per ID. Il browser ricorda la scelta.
Fai clic destro su un punto qualsiasi della mappa e premi **Copia coordinate**. Il browser copia latitudine e longitudine in gradi decimali, per esempio `45.070100, 7.682100`. Se il browser blocca l’accesso agli appunti, puoi copiare manualmente il testo selezionato.

In **Radio e ID catturati**, usa la spunta accanto a una radio per mostrare o nascondere insieme l’ultima posizione, la traccia e i waypoint sulla mappa. La scelta vale fino al ricaricamento della pagina e riguarda solo la mappa. Espandi una radio per inquadrare l’ultima posizione, scaricare il GPX o aprire il ramo **Waypoint ricevuti**. Il ramo mostra data, ora locale e coordinate di ogni waypoint, dal più recente. Selezionare l’ultima posizione o un waypoint rende visibile la radio, centra la mappa e apre il popup. I rami aperti restano espansi quando arrivano nuovi dati.

Il selettore offre inizialmente OpenStreetMap, OpenTopoMap e FreeMap. In **Menu → Gestione provider** puoi aggiungere, modificare, rimuovere o ripristinare i provider. Imposta nome, attribuzione, zoom massimo e URL XYZ con `{z}`, `{x}` e `{y}`. Abilita il download offline solo se la fonte lo permette. Se lasci vuoto l’URL dedicato al download, RescueTrack usa l’URL online. Ogni URL nella tabella TOML `[offline_tile_urls]` imposta la fonte dedicata e abilita il download offline per il provider predefinito corrispondente. Dal primo salvataggio la console usa il catalogo in `data/providers.json`. **Ripristina provider predefiniti** ripropone i provider iniziali con le impostazioni del TOML.

In **Gestione provider**, seleziona **Mappa predefinita** accanto alla mappa da aprire a ogni caricamento della console. L’impostazione iniziale è FreeMap. Il selettore **Cartografia** cambia la mappa per la pagina aperta. **Cache offline (MB)** imposta lo spazio massimo per i tasselli scaricati di ciascun provider, inizialmente **500 MB** (500.000.000 byte). A **0 MB** la cache offline del provider viene svuotata e i suoi download vengono disabilitati. Quando serve spazio, RescueTrack rimuove i tasselli salvati da più tempo. Se la vista da scaricare supera il limite, aumenta la cache o riduci l’area inquadrata.

Nella colonna sinistra, **Tracce GPX e waypoint** elenca i livelli importati. **Carica GPX…** apre tracce, rotte e waypoint da file fino a 8 MiB. Puoi nascondere, inquadrare o rimuovere ogni livello. I livelli importati restano disponibili fino al ricaricamento della pagina e sono indipendenti dalla sessione e dalle sue esportazioni.

Lo stesso pannello include i waypoint fissi **Ricevitore** e **CCR** (Centro di Comando e Controllo). Per entrambi, apri **⋯** e scegli **Imposta posizione…**. Inserisci le coordinate in gradi decimali oppure incolla una coppia come `45.0701, 7.6821` o `45,0701; 7,6821`. Usa **Mostra anteprima sulla mappa** per controllare il punto prima di salvare. I waypoint sono salvati in questo browser. Puoi nasconderli con la casella di spunta oppure usare **Inquadra** nel menu **⋯**.

Per preparare una zona, seleziona la mappa, inquadra l’area da **zoom 12** in su e premi **Scarica mappa offline**. Il pulsante salva i tasselli visibili al livello corrente, entro il dettaglio disponibile dalla fonte. Scarica i tasselli mancanti, illeggibili o più vecchi di 30 giorni. Al termine compare «Mappa pronta offline». Prima di uscire sul campo attiva **Solo mappe locali** e verifica l’area ai livelli di zoom che userai. In questa modalità la cartografia usa solo i tasselli salvati e segnala le aree scoperte. La scelta resta attiva nello stesso browser dopo il riavvio del server. **Vai alla vista offline** torna all’ultima inquadratura scaricata per il provider selezionato. In modalità online, il provider riceve richieste per i tasselli mancanti, da cui può ricavare l’area inquadrata.

Con la configurazione predefinita i tasselli sono in `~/RescueTrack/data/maps`. Se cambi l’URL di download, la nuova fonte usa una cache separata. Le mappe salvate dalle versioni precedenti all’anagrafica richiedono un nuovo download.

### Log delle comunicazioni e GPX

Le righe degli SMS sono evidenziate in ambra. Una busta accanto all’ID della radio segnala gli SMS da leggere, anche se la radio non ha ancora una posizione o i filtri nascondono il messaggio. Clicca sulla riga o attiva il pulsante **SMS · Da leggere** da tastiera per confermare la lettura di quel messaggio. La busta scompare quando hai confermato tutti gli SMS di quella radio presenti nel log. Il browser conserva le conferme anche quando ricarichi la pagina.

![Log della console web con filtri, scelta delle colonne, esportazione CSV ed eventi GPS simulati](docs/screenshots/log.png)

Su smartphone, il log mostra una scheda per comunicazione. La barra inferiore permette di passare tra **Mappa**, **Radio** e **Log**.

![Log su smartphone con schede per i rapporti GPS, le chiamate e gli SMS simulati](docs/screenshots/mobile-log.png)

La tabella delle comunicazioni mostra anche i rapporti senza coordinate utilizzabili. **Esporta CSV** salva le righe filtrate in UTF-8 con la virgola come separatore. Il file include tutti i campi del log del server, anche quelli nascosti nella tabella. **Distanza da CCR** e **Azimut da CCR** sono calcolati nel browser e visibili solo nella tabella.

**Menu → Log del decoder** mostra gli ultimi 64 KiB dell’acquisizione in corso o dell’ultima disponibile. La vista si aggiorna mentre è aperta. I log diagnostici completi si trovano nei file `decoder.log` sul server.

Il GPS incorporato nella voce durante il PTT e i rapporti GPS dei pacchetti dati sono salvati come waypoint nell’archivio GPX e nelle esportazioni. Sono supportati i rapporti NMEA/LOCN e il formato Hytera su UDP compresso verificato con la HP785G. Le risposte Hytera alle richieste di posizione ricevute come NMEA/LOCN senza ora del fix compaiono sulla mappa durante l’ascolto. Questi waypoint usano l’ora di ricezione e il campo **Ora GPS** resta vuoto. Il GPS da PTT resta anche nella traccia dell’archivio. Nella console, il tooltip della riga e il popup sulla mappa mostrano l’origine del waypoint. Gli invii automatici e quelli da tasto dedicato condividono la dicitura **GPS da pacchetto dati**, perché il formato ricevuto è lo stesso. Più rapporti con lo stesso ID radio, orario del punto e coordinate danno un solo waypoint. Sulla mappa e nel GPX esportato dalla sessione, la traccia collega tutte le posizioni in ordine cronologico. Il riconoscimento dei rapporti dati usa il log diagnostico della stessa acquisizione. La console mostra anche gli SMS DMR Short Data UTF-16LE riconosciuti e crea un waypoint se il testo contiene una coppia di coordinate valida e univoca.

Durante l'ascolto, un possibile LOCN resta in attesa del riscontro nel log diagnostico. Alla chiusura, le posizioni rimaste senza riscontro vengono salvate in traccia. Rileggendo i log, RescueTrack corregge anche i rapporti LOCN già salvati in traccia e conserva i punti vocali coincidenti riconosciuti nella stessa acquisizione o in un’altra acquisizione.

La rilettura di `decoder.log` recupera anche i waypoint degli SMS. Le nuove acquisizioni salvano la data UTC di inizio accanto al log per ricostruire gli orari dei messaggi. Per i log precedenti, la data è stimata a partire dall’ultima modifica del file.

### Sessioni di tracciamento

Una sessione raccoglie tracce, waypoint, SMS e chiamate di tutte le radio. **STOP** interrompe la ricezione e **START** la riprende nella stessa sessione.

- **Registra audio** abilita i WAV delle chiamate DMR per la sessione attiva con DSD-neo 2.13.0. All’avvio del server e dopo **Nuova sessione**, la registrazione è disattivata. Se modifichi l’opzione durante l’ascolto, il decoder si riavvia sulla stessa frequenza e la ricezione si interrompe brevemente. Con il ricevitore fermo, l’opzione si applica al prossimo **START**.
- **▶** nel log riproduce una chiamata **Voce** quando DSD-neo ha finalizzato il WAV e RescueTrack l’ha associato alla riga. La durata della registrazione è visibile accanto al pulsante, in minuti e secondi (per esempio `1:05`). Premi **Chiudi player** per interrompere la riproduzione e nascondere i controlli. Puoi riaprire il player con **▶**.
- **Esporta sessione…** scarica uno ZIP con un GPX per radio in `gpx/`, il CSV `comunicazioni.csv` con chiamate, SMS e rapporti GPS della sessione, e i WAV finalizzati in `audio/`, numerati in ordine di inizio. Nel CSV, **Audio** indica il file nello ZIP e le coordinate sono riportate sulle righe che le contengono. Le registrazioni senza un’associazione univoca hanno una riga dedicata. Per i WAV scaduti, la chiamata associata resta nel log e nel CSV, con il campo Audio vuoto.
- **Nuova sessione** azzera il log, l’elenco radio e le tracce attive. Se ci sono modifiche, puoi esportare lo ZIP, continuare senza esportarlo o annullare. Se il ricevitore è in ascolto, riparte sulla stessa frequenza dopo la chiusura del decoder. I dati elaborati durante la chiusura appartengono alla sessione precedente.

La sessione attiva risiede sul server e viene riaperta all’avvio. La console offre l’esportazione ZIP per trasferire i dati sul PC. Su Linux la cartella della sessione e il database attivo sono riservati al proprietario. Un blocco limita l’accesso alla sessione attiva a un server alla volta.

| Dati | Dove trovarli |
| --- | --- |
| Ultimi rapporti della console (fino a 500) | **Esporta CSV** nel pannello del log |
| Posizioni, diagnostica e WAV originali | `data/raw/capture-*/`, con i WAV in `calls/`. I WAV restano sul server dopo l’export e il cambio di sessione, fino all’eventuale scadenza per retention. |
| Archivio GPS per radio | `~/RescueTrack/data/<ID>/<ID>.gpx` per il profilo predefinito, `data/gpx/<ID>/<ID>.gpx` accanto a un TOML alternativo e `/var/lib/rescuetrack/data/gpx/<ID>/<ID>.gpx` per il servizio di sistema. L’impostazione `gpx_dir` ha precedenza. |
| Copia esportabile di tracce, log e audio | **Menu → Sessione di tracciamento → Esporta sessione…** |

## Comandi da terminale

Usa i sottocomandi di `rescuetrack` per gestire gli account, diagnosticare il ricevitore o automatizzare la conversione di file già registrati. L’ascolto live, la gestione delle sessioni e la configurazione operativa si svolgono nella console.

- `rescuetrack users list` elenca nomi e ruoli del profilo.
- `rescuetrack users add NOME --role user` crea un utente normale. Usa `--role admin` per creare un amministratore.
- `rescuetrack users role NOME --role admin` cambia il ruolo di un account.
- `rescuetrack users passwd NOME` reimposta una password e `rescuetrack users delete NOME` elimina un account. Creazione e reset chiedono la password nel terminale con input mascherato.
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
