# RescueTrack

RescueTrack nasce per offrire un modo semplice di **seguire le radio DMR su una mappa** e **salvare un log delle comunicazioni ricevute**. La console riunisce in una sola finestra le ultime posizioni, i percorsi delle radio e gli eventi decodificati. Puoi filtrare il log ed esportarlo in CSV, oppure esportare percorsi e waypoint in GPX.

Il progetto è in sviluppo. La ricezione GPS da una radio Hytera DMR su canale diretto è stata confrontata con SDRTrunk e verificata sulla mappa. La ricezione via ripetitore, l’invio periodico e le prove complete della cartografia offline sono ancora da verificare. [Stato delle prove](TASKS.md)

![Console RescueTrack con una radio di esempio, una traccia GPS, un waypoint e il log delle comunicazioni](docs/screenshots/console.png)

*Console di RescueTrack con dati dimostrativi. Cartografia © [contributori OpenStreetMap](https://www.openstreetmap.org/copyright).*

## Come funziona

1. **Ricezione.** Una chiavetta RTL-SDR ascolta passivamente un canale DMR alla volta. DSD-neo decodifica i rapporti ricevuti e RescueTrack legge il log delle posizioni e l’output diagnostico del decoder.
2. **Tracciamento.** RescueTrack associa ogni posizione valida all’ID della radio e aggiorna la mappa Leaflet. Il GPS incorporato nella voce durante il PTT alimenta la traccia, mentre un rapporto dati NMEA/LOCN crea un waypoint. Il marker apre un riquadro con l’ora e l’età dell’ultima posizione.
3. **Registrazione.** La tabella mostra gli eventi decodificati, compresi quelli senza posizione valida. Le posizioni vengono salvate nella sessione attiva e nell’archivio GPX per radio. Per conservare una copia leggibile del log della console, usa **Esporta CSV**.

## Installazione e avvio

Linux è la piattaforma di riferimento. Serve Python 3.11 o successivo. Per ricevere in diretta servono DSD-neo con supporto RTL-SDR e i permessi USB per la chiavetta.

Per creare i pacchetti per Debian 13 (Trixie) e Ubuntu 26.04 LTS, esegui `./build_deb.sh` su un sistema con Bash, Python 3 e `dpkg-deb`. Lo script salva i due file in `build/deb/` oppure nella directory passata come primo argomento. I pacchetti usano Python e Qt dei repository di sistema. Su Ubuntu serve il componente `universe`.

Per simulare o eseguire l’installazione, entra nella directory dei pacchetti e passa ad APT il file della tua distribuzione. Per esempio, su Ubuntu 26.04:

```bash
cd build/deb
apt-get -s install ./rescuetrack_0.1.0-1~ubuntu26.04.1_all.deb
sudo apt install ./rescuetrack_0.1.0-1~ubuntu26.04.1_all.deb
```

Puoi avviare RescueTrack dal menu delle applicazioni o con `rescuetrack`. Per lo sviluppo puoi usare un ambiente virtuale:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/rescuetrack
```

`rescuetrack` apre la console. Puoi avviarla anche con `python -m rescuetrack` usando il Python dell’ambiente virtuale. Su Windows l’eseguibile dell’ambiente virtuale si trova in `.venv\Scripts`.

Al primo avvio RescueTrack crea `~/RescueTrack/data/` e `~/.config/rescuetrack/config.toml`. Il percorso GPX predefinito è `~/RescueTrack/data/<ID>/<ID>.gpx`, con l’ID DMR in formato decimale. Per indicare un TOML alternativo usa `rescuetrack --config /percorso/config.toml`. I percorsi relativi nel TOML partono dalla cartella del file.

### Configurazione e ascolto

Per iniziare, collega la chiavetta, apri RescueTrack, configura il decoder e aggiungi la frequenza della tua radio in **Menu → Gestione canali**. Seleziona il canale nella barra in alto e premi **START**. Quando la radio invia una posizione, cerca il suo ID in **Radio e ID catturati**. Da **Anagrafica ID** puoi associare all’ID un nome, un colore e un’icona.

Se la console non trova il decoder, apre **Configura DSD-neo…**. Puoi riaprire la finestra dal menu in qualsiasi momento a ricevitore fermo.

- **Installa DSD-neo 2.13.0 (consigliato)** scarica l’AppImage Linux ufficiale per x86-64 o ARM64, verifica il checksum SHA-256 e configura il percorso nella console. Il programma viene salvato in `~/.local/share/rescuetrack/decoder/` (o sotto `$XDG_DATA_HOME`, se configurato). Serve Internet per il download iniziale. La versione è fissa.
- **Usa un decoder già installato o un file locale** accetta il nome di un eseguibile sul PATH, il suo percorso o un’AppImage. Se l’AppImage locale di tipo 2 non è già eseguibile, RescueTrack ne copia una versione eseguibile nella sua cartella personale.

Su Linux RescueTrack avvia le AppImage in modalità di estrazione ed esecuzione per evitare di dipendere da FUSE.

Al primo avvio la console propone una radio di esempio e usa come canale iniziale la frequenza del TOML, se presente. Prima di avviare l’ascolto, libera la chiavetta da altri programmi come SDRTrunk. Premi **STOP** per terminare l’acquisizione e salvare le ultime posizioni ricevute.

In **Opzioni → Ricevitore** puoi impostare il guadagno e la correzione in ppm. Un guadagno di 0 dB seleziona il guadagno automatico. La correzione automatica della frequenza è attiva per impostazione predefinita e parte dal valore ppm configurato. Per usare un valore fisso, disattiva **Correzione automatica della frequenza**. Le modifiche si applicano al prossimo avvio dell’ascolto. [Auto-PPM in DSD-neo](https://github.com/arancormonk/dsd-neo/blob/v2.13.0/docs/cli.md#tools--extras).

Ogni acquisizione conserva `positions.tsv` e `decoder.log` in una sottocartella di `~/RescueTrack/data/raw`. Al riavvio dell’ascolto, RescueTrack rilegge i log precedenti per recuperare i punti mancanti. Due righe con lo stesso ID, orario di ricezione e coordinate rappresentano lo stesso punto in archivio. [Formato del log posizioni di DSD-neo](https://github.com/arancormonk/dsd-neo/blob/v2.13.0/docs/cli.md).

In **Anagrafica ID** e **Gestione canali**, **Esporta CSV…** esporta l'elenco mostrato, comprese le modifiche in corso. **Importa CSV…** sostituisce l'elenco dopo conferma se contiene già voci. Premere **Salva** per applicare le modifiche o **Annulla** per scartarle.

I CSV sono in UTF-8. L'esportazione usa il punto e virgola. L'importazione accetta anche la virgola come separatore. La prima riga contiene le intestazioni.

- Anagrafica ID — `radio_id;name;notes;icon;color`. Le icone ammesse sono `Radio`, `Squadra`, `Veicolo` e `Base`. Il colore usa il formato `#RRGGBB`.
- Gestione canali — `name;frequency_hz;notes`. La frequenza è un numero intero in Hz.

### Mappe online e offline

La mappa usa Leaflet incluso nell'applicazione. Le tracce e i waypoint si formano dagli eventi della sessione. Il popup del marker mostra ora e anzianità dell’ultima posizione. Le posizioni, le tracce e i waypoint rimangono in memoria quando si cambia provider.

In **Menu → Anagrafica mappe…** trovi OpenStreetMap, OpenTopoMap e FreeMap. Puoi aggiungere altre mappe e configurare nome, URL XYZ, zoom massimo nativo e attribuzione. Gli URL richiedono `{z}`, `{x}` e `{y}` e accettano anche `{s}`. L’URL offline è facoltativo quando il gestore consente lo scaricamento dallo stesso URL usato per la consultazione.

Per preparare una zona, seleziona la mappa, inquadra l’area da **zoom 12** in su e premi **Scarica mappa offline**. Il pulsante salva i tasselli visibili al livello corrente, entro il dettaglio disponibile dalla fonte. Scarica i tasselli mancanti, illeggibili o più vecchi di 30 giorni. Al termine compare «Mappa pronta offline». Prima di uscire sul campo attiva **Solo mappe locali** e verifica l’area ai livelli di zoom che userai. In questa modalità la cartografia usa solo i tasselli salvati e segnala le aree scoperte. In modalità online, il provider riceve richieste per i tasselli mancanti, da cui può ricavare l’area inquadrata.

Con la configurazione predefinita i tasselli sono in `~/RescueTrack/data/maps`. Se cambi l’URL di download, la nuova fonte usa una cache separata. Le mappe salvate dalle versioni precedenti all’anagrafica richiedono un nuovo download.

### Log delle comunicazioni e GPX

![Log delle comunicazioni con filtri per radio, operatore e tipo, ricerca testuale ed esportazione CSV](docs/screenshots/log.png)

*Il log con eventi dimostrativi. **Esporta CSV** salva le righe corrispondenti ai filtri attivi.*

La tabella delle comunicazioni mostra anche i rapporti senza coordinate utilizzabili. Puoi filtrarla per ID radio, operatore, tipo o testo e scaricare il risultato con **Esporta CSV**. Il menu offre anche **Log decoder in tempo reale…**. Velocità e direzione vengono dal log `-L`, dove zero indica un dato assente. L'ora GPS in UTC viene mostrata quando il messaggio LOCN nel log diagnostico corrisponde al rapporto per ora di ricezione, ID e coordinate. Gli avvisi con picco RF in dBFS compaiono su righe del ricevitore. La colonna RSSI (dBm) compare di default accanto all'ID radio e mostra «N/D» quando la misura è assente. Quota e SNR restano vuoti quando il decoder non fornisce la misura. La finestra di dettaglio mostra la riga del decoder quando presente. I punti traccia usano l’ora di ricezione. I waypoint LOCN usano l’ora GPS quando disponibile.

Per riordinare le colonne del log, trascina le intestazioni nella posizione desiderata. RescueTrack salva l’ordine e lo ripristina al prossimo avvio.

Il GPS ricevuto in un pacchetto dati NMEA/LOCN, come quello del tasto dedicato, crea un waypoint. Più pacchetti con lo stesso ID radio, ora GPS e coordinate danno un solo waypoint. Il GPS incorporato nella voce durante il PTT aggiunge un punto alla traccia GPX. Il riconoscimento dei pacchetti LOCN usa il log diagnostico della stessa acquisizione. La console mostra anche gli SMS DMR Short Data UTF-16LE riconosciuti e crea un waypoint se il testo contiene una coppia di coordinate valida e univoca.

Durante l'ascolto, un possibile LOCN resta in attesa del riscontro nel log diagnostico. Alla chiusura, le posizioni rimaste senza riscontro vengono salvate in traccia. Rileggendo i log, RescueTrack corregge anche i rapporti LOCN già salvati in traccia e conserva i punti vocali coincidenti riconosciuti nella stessa acquisizione.

Per visualizzare lo storico GPX di una radio, scegli **Carica traccia GPX…** dal menu contestuale di **Tracce GPX e waypoint** o **Tracce GPX** e apri il relativo file `~/RescueTrack/data/<ID>/<ID>.gpx`. La console aggiunge la traccia come livello della mappa. Dal menu contestuale dell’operatore, **Esporta GPX…** salva la sua traccia e i suoi waypoint della sessione.

### Sessioni di tracciamento

Una sessione raccoglie le tracce e i waypoint ricevuti da tutte le radio. **STOP** interrompe la ricezione e **START** la riprende nella stessa sessione.

- **Menu → Sessione di tracciamento → Salva sessione come…** esporta una copia `.rtsession` che puoi riaprire in seguito.
- **Nuova sessione** azzera la mappa e **Apri sessione…** carica una copia salvata. Entrambe le operazioni richiedono il ricevitore fermo. Se la sessione corrente contiene punti, la console la conserva prima in un file datato.
- Ogni punto valido viene salvato automaticamente prima della visualizzazione. Al prossimo avvio, anche dopo un crash, la console ricostruisce marker e tracce dai punti già registrati nella sessione attiva.

La sessione attiva e le copie datate si trovano in `~/RescueTrack/data/sessions/` con la configurazione predefinita. Con `--config` alternativo si trovano in `data/sessions/` accanto al TOML. Nel file di sessione vengono conservati i punti GPS e i waypoint. Su Linux la console riserva la cartella delle sessioni e il database attivo al proprietario. I permessi delle sessioni esistenti vengono corretti alla riapertura. I rapporti diagnostici rimangono nei log del decoder. L’archivio GPX per radio continua a essere aggiornato durante la ricezione.

| Cosa vuoi conservare | Dove trovarlo |
| --- | --- |
| Eventi visibili nel log della console | **Esporta CSV** nel pannello del log |
| Posizioni e diagnostica originali del decoder | `data/raw/`, in una cartella per acquisizione |
| Archivio GPS per radio | `data/<ID>/<ID>.gpx` |
| Una copia riapribile della sessione GPS | **Menu → Sessione di tracciamento → Salva sessione come…** |

## Comandi da terminale

Usa i sottocomandi di `rescuetrack` per diagnosticare il ricevitore o automatizzare la conversione di file già registrati. L’ascolto live, la gestione delle sessioni e la configurazione operativa si svolgono nella console.

- `rescuetrack devices` elenca le chiavette RTL-SDR tramite il decoder configurato nella console o, in assenza di una preferenza salvata, nel TOML. Ferma l’ascolto prima di eseguirlo.
- `rescuetrack import-log positions.tsv` importa nell’archivio GPX un log prodotto da DSD-neo con `-L`. Usa `--output CARTELLA` per scrivere altrove e `--timezone Europe/Rome` per un log registrato in ora locale. Il fuso predefinito è UTC. Le ore ambigue o inesistenti durante il cambio dell’ora vengono scartate.
- `rescuetrack --help` mostra la sintassi. `rescuetrack --version` mostra la versione installata.

Inserisci `--config` prima del sottocomando. Dopo aver aggiornato un’installazione precedente, usa `rescuetrack` per aprire la console e avviare l’ascolto.

## Test automatici

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/rescuetrack import-log tests/fixtures/dsd-neo-positions.tsv --output data/test-gpx
```

La fixture è sintetica.

## Licenza

RescueTrack è software open source distribuito con licenza GNU General Public License, versione 3 (GPL-3.0-only). [Testo della licenza](LICENSE)

Leaflet è incluso con la propria licenza BSD a 2 clausole. [Licenza di Leaflet](src/rescuetrack/gui/map/LEAFLET-LICENSE)
