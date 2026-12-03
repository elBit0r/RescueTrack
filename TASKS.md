# Stato del progetto RescueTrack

## Task 1 — Ricezione DMR e archivio GPX

**Completato.** RescueTrack usa DSD-neo con RTL-SDR per ascoltare dalla console una frequenza configurabile. Il comando `import-log` importa anche log registrati. L’archivio GPX 1.1 conserva un file per ID radio, con aggiornamento atomico, deduplica e recupero dei punti dai log al riavvio.

- Una prova su canale diretto con RTL-SDR Blog V4 e DSD-neo 2.13.0 ha prodotto cinque rapporti per una radio, tra cui un rapporto GPS incorporato nella voce e quattro messaggi NMEA/LOCN. Il guadagno richiesto era 9 dB (8,7 dB effettivi), dopo avvisi di saturazione con il guadagno automatico. L’operatore ha confermato il confronto di ID e coordinate con SDRTrunk.
- Una prova successiva ha prodotto rapporti per due radio. I file di archivio sono stati verificati con lo schema GPX 1.1.

## Task 2 — Console operativa e cartografia

**In corso.** L’operatore ha confermato la visualizzazione in mappa di una posizione ricevuta da una radio reale.

- [x] Unificare l’avvio in `rescuetrack`. La console si apre per impostazione predefinita e gestisce l’ascolto live. I sottocomandi `devices` e `import-log` restano disponibili per diagnosi e conversione.
- [x] Mostrare marker per ID, tracce, waypoint e un popup con ora e anzianità dell’ultima posizione. Attenuare il marker oltre la soglia configurabile.
- [x] Salvare automaticamente le posizioni della sessione attiva e ripristinarle al riavvio. Salvare e riaprire copie `.rtsession`.
- [x] Caricare lo storico GPX come livello della mappa ed esportare traccia e waypoint di un operatore dalla sessione.
- [x] Configurare il decoder dalla console e importare o esportare anagrafica radio e canali in CSV.
- [x] Filtrare ed esportare il log delle comunicazioni, consultare il log del decoder in tempo reale e mostrare gli SMS DMR Short Data UTF-16LE riconosciuti. Gli SMS con coordinate valide e univoche generano waypoint.
- [x] Gestire più fonti cartografiche, salvare i tasselli della vista da zoom 12 e riusare i tasselli locali. La modalità **Solo mappe locali** disattiva nel codice il recupero dei tasselli mancanti dal provider.



## Attività e verifiche aperte

- [ ] Provare separatamente la ricezione GPS via ripetitore. Annotare frequenza di uscita, color code, slot ed esito per PTT e invio periodico.
- [ ] Rendere sempre visibili l’ora dell’ultima posizione e l’età del dato. Sono consultabili nel popup del marker.
- [ ] Verificare in Qt/Leaflet il caricamento di un’area scaricata dopo il riavvio, con la rete disconnessa, e la resa dei GPX importati. Il gestore Qt ha già letto i due GPX della prova e passato le tracce alla mappa.
- [ ] Verificare a livello di rete l’assenza di richieste cartografiche esterne con **Solo mappe locali**, anche in presenza di tasselli mancanti.

Per le prove radio, confrontare ID e coordinate con SDRTrunk, tenendo conto dell’arrotondamento del log, e controllare il GPX prodotto. Con un solo ricevitore, ripetere la trasmissione a radio ferma dopo aver cambiato decoder.
