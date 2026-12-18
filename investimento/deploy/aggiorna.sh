#!/usr/bin/env bash
# Scarica l'ultima versione dal repository, aggiorna le librerie e riavvia il servizio.
set -euo pipefail
CARTELLA="$(cd "$(dirname "$0")/.." && pwd)"
git -C "$CARTELLA/.." pull --ff-only
"$CARTELLA/.venv/bin/pip" install -r "$CARTELLA/requirements.txt"
sudo systemctl restart tradebot
sleep 3
systemctl --no-pager status tradebot | head -n 12
