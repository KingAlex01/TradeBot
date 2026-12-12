import os
import tkinter as tk
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from segnali import FINE, PASSO, Registro, demo, leggi, numero


class Finestra:
    def __init__(self, root):
        self.root = root
        root.title("Segnali intraday")
        root.geometry("720x470")
        root.minsize(630, 440)
        self.base = Path(__file__).resolve().parent
        self.reale = Registro(self.base / "registro.sqlite3")
        self.reale.db.execute("CREATE TABLE IF NOT EXISTS fonte (id INTEGER PRIMARY KEY, percorso TEXT)")
        saved = self.reale.db.execute("SELECT percorso FROM fonte WHERE id=1").fetchone()
        self.path = Path(saved[0]) if saved else None
        self.prova = Registro(":memory:")
        self.dati_demo = demo()
        self.ora_demo = self.dati_demo[4].fine
        self.cache = []
        self.firma = None
        self.modo, self.feed, self.titolo, self.dettagli = [tk.StringVar() for _ in range(4)]
        box = ttk.Frame(root, padding=22)
        box.pack(fill="both", expand=True)
        ttk.Label(box, textvariable=self.modo, font=("Segoe UI", 13, "bold")).pack(anchor="w")
        ttk.Label(box, textvariable=self.feed, wraplength=590).pack(anchor="w", pady=(5, 15))
        ttk.Separator(box).pack(fill="x")
        ttk.Label(box, textvariable=self.titolo, font=("Segoe UI", 18, "bold")).pack(anchor="w", pady=(15, 5))
        ttk.Label(box, textvariable=self.dettagli, wraplength=590, justify="left").pack(anchor="w")
        azioni = ttk.Frame(box)
        azioni.pack(anchor="w", pady=15)
        self.acquisto = ttk.Button(azioni, text="Registra prezzo di acquisto", command=self.conferma)
        self.ignora = ttk.Button(azioni, text="Ignora ingresso", command=lambda: self.chiudi("ignorato"))
        self.vendita = ttk.Button(azioni, text="Segna posizione chiusa", command=lambda: self.chiudi("chiuso"))
        for w in (self.acquisto, self.ignora, self.vendita):
            w.pack(side="left", padx=(0, 5))
        comandi = ttk.Frame(box)
        comandi.pack(side="bottom", fill="x")
        self.avanza = ttk.Button(comandi, text="Avanza demo di 5 minuti", command=self.passo)
        self.avanza.pack(side="left")
        ttk.Button(comandi, text="Apri flusso CSV locale…", command=self.scegli).pack(side="right")
        self.tick()

    @property
    def registro(self):
        return self.reale if self.path else self.prova

    def scegli(self):
        path = filedialog.askopenfilename(filetypes=[("Barre a 5 minuti", "*.csv")])
        if not path:
            return
        try:
            leggi(path)
        except (ValueError, OSError) as err:
            messagebox.showerror("Flusso illeggibile", str(err))
            return
        self.path = Path(path)
        self.firma = None
        with self.reale.db:
            self.reale.db.execute("INSERT OR REPLACE INTO fonte VALUES (1,?)", (path,))
        self.refresh()

    def passo(self):
        if self.ora_demo >= self.dati_demo[-1].fine:
            self.prova.db.close()
            self.prova = Registro(":memory:")
            self.ora_demo = self.dati_demo[4].fine
        else:
            self.ora_demo += PASSO
        self.refresh()

    def conferma(self):
        r = self.registro.attivo()
        if not r or r["stato"] != "proposto":
            return
        prompt = ("Prezzo fittizio di acquisto in euro" if not self.path else
                  "Prezzo medio effettivamente eseguito su Trading 212, in euro")
        valore = simpledialog.askstring("Registra acquisto", prompt, parent=self.root,
                    initialvalue="" if self.path else f'{r["riferimento"]:.3f}')
        if valore is None:
            return
        try:
            prezzo = numero(valore)
        except ValueError:
            messagebox.showerror("Prezzo non valido", "Inserisci un prezzo positivo in euro.")
            return
        self.refresh()
        if not self.registro.cambia(r["giorno"], "proposto", "aperto", prezzo=prezzo):
            messagebox.showinfo("Ingresso scaduto", "Il segnale è scaduto. Verifica la posizione sul conto.")
        self.refresh()

    def chiudi(self, esito):
        r = self.registro.attivo()
        if r:
            self.registro.cambia(r["giorno"], r["stato"], esito)
        self.refresh()

    def tick(self):
        try:
            self.refresh()
        finally:
            self.root.after(4000, self.tick)

    def refresh(self):
        ora = datetime.now() if self.path else self.ora_demo
        barre = []
        if self.path:
            self.modo.set("Flusso locale  ·  " + self.path.name)
            try:
                st = os.stat(self.path)
                firma = (st.st_mtime_ns, st.st_size, st.st_ino)
                if self.firma != firma:
                    self.cache = leggi(self.path)
                    self.firma = firma
                barre = self.cache
                visibili = [b for b in barre if b.fine.date() == ora.date() and b.fine <= ora]
                ultima = max((b.fine for b in visibili), default=None)
                attesa = ora.replace(minute=ora.minute // 5 * 5, second=0, microsecond=0)
                stato = "Attesa dati aggiornati"
                if ultima == attesa:
                    stato = "Ricevuta barra corrente"
                self.feed.set(stato + (f" • ultima barra {ultima:%H:%M}." if ultima else " • nessuna barra odierna."))
            except (OSError, ValueError) as err:
                self.feed.set(f"Prezzi sospesi • {err}")
        else:
            self.modo.set("Demo  ·  prezzi e titoli fittizi")
            self.feed.set(f"Seduta simulata • {ora:%H:%M} • 2 titoli in euro")
            barre = [b for b in self.dati_demo if b.fine <= ora]
        evento = self.registro.aggiorna(barre, ora)
        r = self.registro.attivo()
        stato = r["stato"] if r else None
        if not r:
            passato = self.registro.db.execute("SELECT stato FROM avvisi WHERE giorno=?",
                                               (ora.date().isoformat(),)).fetchone()
            self.titolo.set("Seduta conclusa" if passato or ora.time() >= FINE else "In attesa di un ingresso")
            self.dettagli.set("Un solo avviso di ingresso per seduta." if passato else
                              "Il bot cerca una chiusura a 5 minuti sopra il massimo dei primi 15 minuti.")
        else:
            nome = {"proposto": "Possibile ingresso", "aperto": "Posizione monitorata",
                    "uscita": "Avviso di uscita"}[stato]
            self.titolo.set(f'{nome}  ·  {r["simbolo"]}')
            if stato == "proposto":
                fine = datetime.fromisoformat(r["ora"])
                self.dettagli.set(f'Alle {fine:%H:%M} il titolo ha superato {r["massimo"]:.3f} €. '
                    f'Lettera osservata {r["riferimento"]:.3f} €. Segnale valido fino alle {(fine+PASSO):%H:%M}.')
            else:
                p = r["eseguito"]
                self.dettagli.set((r["motivo"] + "\n" if r["motivo"] else "") +
                    f'Acquisto {p:.3f} €   •   Soglia bassa {p*0.99:.3f} €   •   Soglia alta {p*1.02:.3f} €\n'
                    'Verifica a fine barra. Promemoria di chiusura alle 17:25.')
                if self.path and stato == "aperto":
                    recenti = [b.fine for b in barre if b.simbolo == r["simbolo"] and b.fine <= ora]
                    ultima = max(recenti, default=None)
                    if not ultima or ora - ultima > PASSO + timedelta(seconds=75):
                        self.feed.set("Prezzi del titolo in posizione assenti o in ritardo • verifica sul conto.")
        for widget, enabled in ((self.acquisto, stato == "proposto"), (self.ignora, stato == "proposto"),
                                (self.vendita, stato in ("aperto", "uscita")), (self.avanza, not self.path)):
            widget.state(["!disabled" if enabled else "disabled"])
        self.avanza.configure(text="Ricomincia demo" if self.ora_demo >= self.dati_demo[-1].fine else
                              "Avanza demo di 5 minuti")
        if evento:
            self.root.bell()
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(1300, lambda: self.root.attributes("-topmost", False))


if __name__ == "__main__":
    root = tk.Tk()
    Finestra(root)
    root.mainloop()
