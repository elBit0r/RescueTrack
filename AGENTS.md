# Istruzioni per gli agenti IA

- RescueTrack riceve posizioni e comunicazioni DMR tramite DSD-neo e RTL-SDR. Consulta `README.md` per l’uso e `TASKS.md` per requisiti, roadmap e stato delle prove.
- Il progetto usa Python 3.11 o successivo. L’interfaccia operativa è web e vive in `src/rescuetrack/web.py` e `src/rescuetrack/web_assets/`. Mantieni l’acquisizione, le sessioni e i cataloghi indipendenti dall’interfaccia. Server e pacchetto devono funzionare senza Qt o un ambiente grafico.
- L’avvio predefinito apre il server in primo piano. `--setup` configura bind, porta e password e installa o seleziona DSD-neo da terminale. Nel pacchetto Debian, il setup di sistema permette di scegliere l’avvio manuale o automatico con `rescuetrack.service`.
- `./build_deb.sh` genera il pacchetto `rescuetrack` per Debian 13 e Ubuntu 26.04 in `build/deb/`. Verifica installazione, configurazione e servizio su macchine di prova dedicate.

Esegui i comandi dalla radice del progetto con l’ambiente verificato in uso.

```bash
.venv/bin/python main.py
.venv/bin/python main.py --setup
.venv/bin/python -m unittest discover -s tests
```

Per le modifiche alla console verifica i flussi toccati in un browser. Usa `--config` con un TOML temporaneo per le prove che scrivono dati. Distingui le prove con dati sintetici o decoder simulato da quelle con una chiavetta reale. Aggiorna la documentazione quando cambia il comportamento per l’utente.
