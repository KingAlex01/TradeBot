import queue
import sqlite3
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import ttk

from avvisi_telegram import associa, consegna, prepara


class Telegram:
    def __init__(self, root, db, path):
        self.root, self.db, self.path = root, db, path
        prepara(db)
        self.invio = None
        self.osserva = None
        self.prezzi_grafico = None
        self.finestra = None
        self.stato = tk.StringVar(value="Telegram da collegare")

    def aggiorna(self):
        chat = self.db.execute("SELECT nome FROM telegram_chat").fetchone()
        if not chat:
            self.stato.set("Telegram da collegare")
            return
        ultimo = self.db.execute("SELECT tipo,stato,info FROM telegram_coda ORDER BY creato DESC LIMIT 1").fetchone()
        stato = f"Telegram · @{chat[0]}"
        if ultimo:
            stato += f" · ultimo {ultimo[0]}: {ultimo[1]}"
            if ultimo[2]:
                stato += " · " + ultimo[2]
        self.stato.set(stato)
        if self.invio and self.invio.is_alive():
            return
        if self.db.execute("""SELECT 1 FROM telegram_coda WHERE (stato='attesa'
                AND (prossimo<=? OR scade<=?)) OR (stato='in invio' AND prossimo<=?) LIMIT 1""",
                (time.time(),time.time(),time.time())).fetchone():
            self.invio = threading.Thread(target=self.spedisci,daemon=True)
            self.invio.start()

    def spedisci(self):
        db = sqlite3.connect(self.path,timeout=10)
        try:
            db.row_factory = sqlite3.Row
            consegna(db,self.osserva,self.prezzi_grafico)
        finally:
            db.close()

    def apri(self):
        if self.finestra and self.finestra.winfo_exists():
            self.finestra.lift()
            return
        win = self.finestra = tk.Toplevel(self.root)
        win.title("Collega Telegram")
        box = ttk.Frame(win,padding=16)
        box.pack(fill="both",expand=True)
        ttk.Label(box,textvariable=self.stato,wraplength=500).pack(anchor="w")
        chat = self.db.execute("SELECT nome FROM telegram_chat").fetchone()
        if chat:
            def disattiva():
                with self.db:
                    self.db.execute("DELETE FROM telegram_chat")
                    self.db.execute("UPDATE telegram_coda SET stato='disattivato' WHERE stato='attesa'")
                self.aggiorna()
                win.destroy()
            ttk.Button(box,text="Disattiva gli avvisi Telegram",command=disattiva).pack(pady=8)
            return
        ttk.Label(box,text="Crea un bot con /newbot in @BotFather e incolla qui il token.",
                  wraplength=480).pack(anchor="w",pady=(12,3))
        ttk.Button(box,text="Apri @BotFather",command=lambda:webbrowser.open("https://t.me/BotFather")).pack(anchor="w")
        campo = ttk.Entry(box,show="•",width=52)
        campo.pack(fill="x",pady=8)
        messaggio=tk.StringVar()
        ttk.Label(box,textvariable=messaggio,wraplength=470).pack(anchor="w")
        annulla=threading.Event()
        win.bind("<Destroy>",lambda e: annulla.set() if e.widget==win else None)
        link=ttk.Button(box,text="Apri la chat e premi Avvia")
        comando=ttk.Entry(box,width=48)

        def avvia():
            token=campo.get().strip()
            if not token:
                messaggio.set("Inserisci il token fornito da @BotFather.")
                return
            campo.delete(0,"end")
            campo.state(["disabled"])
            verifica.state(["disabled"])
            messaggio.set("Verifica del bot in corso…")
            eventi=queue.Queue()
            threading.Thread(target=associa,args=(token,eventi,annulla),daemon=True).start()

            def ricevi():
                try:
                    tipo,dati=eventi.get_nowait()
                except queue.Empty:
                    win.after(300,ricevi)
                    return
                if tipo=="link":
                    nome,codice=dati
                    indirizzo=f"https://t.me/{nome}?start={codice}"
                    messaggio.set(f"Apri @{nome} con il pulsante e premi Avvia. Dal telefono puoi anche inviare il comando qui sotto nella chat privata del bot, entro 5 minuti.")
                    link.configure(command=lambda:webbrowser.open(indirizzo))
                    link.pack(anchor="w",pady=5)
                    comando.configure(state="normal")
                    comando.delete(0,"end")
                    comando.insert(0,"/start "+codice)
                    comando.configure(state="readonly")
                    comando.pack(anchor="w")
                    win.after(300,ricevi)
                elif tipo=="collegato":
                    with self.db:
                        self.db.execute("INSERT OR REPLACE INTO telegram_chat VALUES(1,?,?,?)",dati)
                    self.aggiorna()
                    win.destroy()
                else:
                    messaggio.set(dati)
                    campo.state(["!disabled"])
                    verifica.state(["!disabled"])
                    link.pack_forget()
                    comando.pack_forget()
            win.after(300,ricevi)
        verifica=ttk.Button(box,text="Collega la mia chat",command=avvia)
        verifica.pack(anchor="w",pady=8)
