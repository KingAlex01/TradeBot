#!/usr/bin/env bash
# Copia coerente del database anche con il servizio in funzione. Tiene gli ultimi 14 giorni.
# Uso: backup.sh [cartella dati]
set -euo pipefail
DATI="${1:-$HOME/tradebot-dati}"
CARTELLA="$(cd "$(dirname "$0")/.." && pwd)"
"$CARTELLA/.venv/bin/python" - "$DATI" <<'PY'
import datetime, pathlib, sqlite3, sys
dati = pathlib.Path(sys.argv[1])
origine = dati / "mercati.sqlite3"
if not origine.exists():
    sys.exit(0)
cartella = dati / "backup"
cartella.mkdir(exist_ok=True)
destinazione = cartella / f"mercati-{datetime.date.today().isoformat()}.sqlite3"
sorgente, copia = sqlite3.connect(origine), sqlite3.connect(destinazione)
with copia:
    sorgente.backup(copia)
copia.close()
sorgente.close()
for vecchio in sorted(cartella.glob("mercati-*.sqlite3"))[:-14]:
    vecchio.unlink()
PY
