#!/usr/bin/env bash
# Installa TradeBot come servizio su Ubuntu (VM Oracle Cloud Always Free o qualsiasi VPS).
# Uso: bash installa.sh [indirizzo del repository]
# Da eseguire come utente normale (es. ubuntu), non come root: chiede sudo quando serve.
set -euo pipefail

REPO="${1:-https://github.com/KingAlex01/TradeBot.git}"
DEST="$HOME/TradeBot"
CARTELLA="$DEST/investimento"
DATI="$HOME/tradebot-dati"

echo "==> Pacchetti di sistema"
sudo apt-get update -y
sudo apt-get install -y git python3 python3-venv python3-pip tzdata
sudo timedatectl set-timezone Europe/Rome || true

# Le macchine piccole (es. VM.Standard.E2.1.Micro, 1 GB) restano senza memoria durante
# l'installazione delle librerie o il disegno dei grafici: si aggiunge uno swap da 2 GB.
memoria_kb=$(awk '/MemTotal/ {print $2}' /proc/meminfo)
if [ "$memoria_kb" -lt 2000000 ] && ! swapon --show | grep -q .; then
    echo "==> Poca memoria ($((memoria_kb/1024)) MB): creo uno swap da 2 GB"
    sudo fallocate -l 2G /swapfile || sudo dd if=/dev/zero of=/swapfile bs=1M count=2048
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile
    sudo swapon /swapfile
    grep -q "^/swapfile " /etc/fstab || echo "/swapfile none swap sw 0 0" | sudo tee -a /etc/fstab > /dev/null
fi

echo "==> Codice"
if [ -d "$DEST/.git" ]; then
    git -C "$DEST" pull --ff-only
else
    git clone "$REPO" "$DEST"
fi

echo "==> Ambiente Python"
python3 -m venv "$CARTELLA/.venv"
"$CARTELLA/.venv/bin/pip" install --upgrade pip
"$CARTELLA/.venv/bin/pip" install -r "$CARTELLA/requirements.txt"

echo "==> Cartella dati e chiavi"
mkdir -p "$DATI/backup"
chmod 700 "$DATI"
if [ ! -f "$DATI/tradebot.env" ]; then
    cp "$CARTELLA/deploy/tradebot.env.esempio" "$DATI/tradebot.env"
fi
chmod 600 "$DATI/tradebot.env"

echo "==> Servizio systemd"
sed -e "s|@UTENTE@|$USER|g" -e "s|@CARTELLA@|$CARTELLA|g" -e "s|@DATI@|$DATI|g" \
    "$CARTELLA/deploy/tradebot.service" | sudo tee /etc/systemd/system/tradebot.service > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable tradebot

echo "==> Backup giornaliero del database (23:30, ultimi 14 giorni)"
chmod +x "$CARTELLA/deploy/"*.sh
( crontab -l 2>/dev/null | grep -v "# tradebot-backup" || true
  echo "30 23 * * * $CARTELLA/deploy/backup.sh $DATI # tradebot-backup" ) | crontab -

cat <<FINE

Installazione completata. Passi successivi:
  1. nano $DATI/tradebot.env            (incolla TELEGRAM_TOKEN, salva con Ctrl+O, esci con Ctrl+X)
  2. cd $CARTELLA && set -a && . $DATI/tradebot.env && set +a
  3. TRADEBOT_DB=$DATI/mercati.sqlite3 .venv/bin/python servizio.py --controlla
  4. TRADEBOT_DB=$DATI/mercati.sqlite3 .venv/bin/python servizio.py --collega
  5. sudo systemctl start tradebot && journalctl -u tradebot -f
FINE
