# Stato del progetto RescueTrack

## Task 1 — Ricezione DMR e archivio GPX

**Completato.** RescueTrack usa DSD-neo con RTL-SDR per ascoltare dalla console una frequenza configurabile. Il comando `import-log` importa anche log registrati. L’archivio GPX 1.1 conserva un file per ID radio, con aggiornamento atomico, deduplica e recupero dei punti dai log al riavvio.

- Una prova su canale diretto con RTL-SDR Blog V4 e DSD-neo 2.13.0 ha prodotto cinque rapporti per una radio, tra cui un rapporto GPS incorporato nella voce e quattro messaggi NMEA/LOCN. Il guadagno richiesto era 9 dB (8,7 dB effettivi), dopo avvisi di saturazione con il guadagno automatico. L’operatore ha confermato il confronto di ID e coordinate con SDRTrunk.
- Una prova successiva ha prodotto rapporti per due radio. I file di archivio sono stati verificati con lo schema GPX 1.1.

## Requisiti della distribuzione web

- Un pacchetto `rescuetrack` per ciascuna distribuzione obiettivo, Debian 13 e Ubuntu 26.04. L’installazione funziona su un host senza display.
- `rescuetrack --setup` configura bind IPv4/IPv6, porta e il primo amministratore del profilo. La password è obbligatoria per il nuovo account e viene digitata con input mascherato.
- `rescuetrack` avvia il server in primo piano. `sudo rescuetrack --setup` permette di avviare il servizio con account dedicato e abilitarlo al boot, oppure mantenerlo in modalità manuale.
- Cataloghi CSV, sessioni, acquisizione, log delle comunicazioni, esportazioni GPX e cartografia sono accessibili dalla console web. La CLI include i sottocomandi `devices`, `import-log` e `users`.
- La console usa HTTPS. Il setup genera un certificato autofirmato quando il TOML non indica una coppia di file PEM.
- Il setup installa DSD-neo da terminale o seleziona un decoder locale per lo stesso account che esegue il server.

## Roadmap

### 1. Distribuzione e accettazione

- [x] Rimuovere il frontend Qt, spostare gli asset usati dal browser e unificare entry point e pacchetto.
- [x] Integrare il setup interattivo e l’unità systemd con avvio su richiesta e abilitazione al boot.
- [x] Integrare nel setup da terminale il download verificato di DSD-neo e la selezione di un eseguibile locale.
- [x] Abilitare HTTPS e verificare su loopback con TOML temporanei il setup e il riuso dell’autofirmato, l’apertura della console in Chromium e l’autenticazione con un certificato firmato da una CA di prova.
- [x] Costruire il pacchetto via SSH con `build_raspbian.sh` e provarlo su Raspberry Pi 4 con Raspberry Pi OS 13 ARM64. APT ha installato `0.1.0-5~rpi13u1`, systemd ha avviato la console con l’account `_rescuetrack` e le risorse HTTP hanno risposto su loopback. Il servizio è stato fermato a fine prova e l’avvio al boot è rimasto disabilitato.
- [ ] Installare su VM pulite Debian 13 e Ubuntu 26.04. Verificare setup, accesso con password, avvio manuale, stop, riavvio automatico dopo reboot, passaggio da servizio a manuale e aggiornamento dal pacchetto precedente con dati esistenti.
- [ ] Provare DSD-neo e RTL-SDR con l’account di servizio, incluse le regole udev e la chiusura dell’acquisizione allo stop del servizio.
- [x] Verificare con decoder simulato il recupero dopo uscita e dopo assenza di Sync, il comando **STOP** durante il backoff in Chromium, le risposte di `/healthz` e l’invio di `READY=1` e `WATCHDOG=1` a un socket Unix locale.
- [ ] Verificare il recupero dopo scollegamento della RTL-SDR e il riavvio del servizio alla scadenza del watchdog su un host systemd di prova.

### 2. Funzioni operative nel browser

- [x] Gestire ricezione, frequenza, canali e anagrafica CSV, sessioni, marker e waypoint, filtri ed esportazioni CSV e GPX.
- [x] Gestire gli account da console e CLI, riservare canali salvati e anagrafica ID agli amministratori e consentire il cambio della frequenza di ascolto a entrambi i ruoli.
- [x] Aggiungere le impostazioni del ricevitore, la diagnostica e il log del decoder nel browser.
- [x] Aggiungere caricamento dello storico GPX come livello mappa e gestione dei provider cartografici nel browser.
- [x] Rendere visibili ora e anzianità dell’ultima posizione anche nell’elenco radio.
- [x] Rendere la console installabile da Chrome con l’icona RescueTrack e l’apertura in una finestra dedicata. Chromium ha verificato il manifest e i criteri di installabilità su HTTPS con autenticazione e configurazione temporanea.
- [x] Verificare il riuso delle mappe offline dopo il riavvio e l’assenza di richieste esterne con **Solo mappe locali**, anche quando mancano tasselli.
- [x] Aggiungere la registrazione voce DMR su richiesta e il pulsante **Play** sulle righe del log con audio associato. La registrazione è disattivata all’avvio e per ogni nuova sessione.
- [x] Esportare la sessione in uno ZIP con un GPX per radio, il CSV delle comunicazioni con le coordinate disponibili e i WAV in ordine cronologico. I WAV originali restano sul server. Il caricamento di sessioni dal PC è stato rimosso dalla console e dall’API.

La prova nel browser ha usato un TOML temporaneo, un decoder simulato, un GPX sintetico e un provider di tasselli su loopback. Dopo il riavvio del server, la vista offline ha riutilizzato i tasselli salvati. Fuori dalla zona scaricata, il browser ha segnalato i tasselli mancanti e non ha effettuato richieste esterne. Il provider simulato non ha ricevuto richieste durante la prova in modalità locale.

### 3. Crescita delle catture e tempi di START

- [x] Saltare le catture già consolidate e applicare limiti configurabili per età o per spazio a log diagnostici e WAV.
- [x] Verificare con dati sintetici il recupero di GPS e waypoint dopo un arresto anomalo, la mancata rilettura delle catture consolidate e la rimozione dei file più vecchi. In Chromium, con un TOML temporaneo e un decoder simulato, sono stati verificati START, STOP, la riproduzione prima della scadenza, l’export dopo la scadenza e il successivo START.

### 4. Prove radio

- [x] Verificare registrazione, riproduzione ed export di chiamate DMR con una RTL-SDR reale. Il 5 dicembre 2026, con una RTL-SDR Blog V4 e DSD-neo 2.13.0 su 169,800 MHz, sono stati registrati quattro WAV dalla radio 20300, gruppo 1954, slot 1, color code 1. In Chromium ogni pulsante **Play** ha avviato il WAV della propria riga. I quattro WAV nello ZIP erano in ordine cronologico, identici agli originali e collegati alle rispettive righe del CSV. Dopo **STOP**, DSD-neo ha rilasciato la chiavetta.
- [x] Verificato con apparati reali che il ripetitore inoltra i dati GPS inviati automaticamente dalle radio.
- [x] Su 169,800 MHz, DSD-neo 2.13.0 e una RTL-SDR Blog V4 hanno ricevuto tre risposte GPS Hytera `NMEA / LOCN` senza ora del fix. Riproducendo la cattura nella console con un decoder simulato e un profilo temporaneo, i tre waypoint sono comparsi durante l’ascolto e sono stati salvati nel GPX. Nella successiva prova dal vivo del 23 dicembre 2026, la radio 20100 ha risposto a due richieste: l’operatore ha confermato la visualizzazione in mappa e il GPX conteneva due waypoint.
- [ ] Ripetere i flussi operativi nel browser con decoder reale e confrontare ID e coordinate con SDRTrunk. Controllare il GPX prodotto. Con un solo ricevitore, ripetere la trasmissione a radio ferma dopo aver cambiato decoder.
