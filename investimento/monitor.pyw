import json
import logging
import subprocess
import sys
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

from diario import REGOLA
from mercati import categoria, evento_societario
from momentum import REGOLA_MOMENTUM
from motore import Motore, percorso_db
import trend
from avvisi_telegram import Riscontro, origine, orario, prezzo_avviso
from segnali import numero
from pannello_telegram import Telegram
from statistiche import report, testo_slippage

BASE = Path(__file__).resolve().parent
LOG = logging.getLogger("monitor")


def ora(t):
    return datetime.fromtimestamp(t).strftime("%d/%m %H:%M") if t else "—"


def tabella(parent, colonne):
    box = ttk.Frame(parent)
    box.pack(fill="both", expand=True)
    tree = ttk.Treeview(box, columns=[k for k,_ in colonne], show="headings", selectmode="browse")
    for k,w in colonne:
        tree.heading(k,text=k)
        tree.column(k,width=w,minwidth=45,stretch=k in ("Titolo","Strumento","Stato","Riscontro"))
    scroll = ttk.Scrollbar(box, command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right",fill="y")
    tree.pack(fill="both",expand=True)
    return tree


class Monitor:
    def __init__(self, root):
        self.root = root
        root.title("Mercati e notizie")
        root.geometry("1080x690")
        root.minsize(800,520)
        # Il ciclo (scansioni, regole, prove, Groq, IEX, flussi in diretta) e' quello di motore.py,
        # lo stesso del servizio sul server. La finestra lo mostra e gestisce la coda Telegram.
        self.motore = Motore(percorso_db(), BASE/"strumenti.csv", avvisa=self.avvisa, diretta=False,
                             root=root, invia_telegram=False)
        self.diario = self.motore.diario
        self.groq = self.motore.groq
        self.telegram = Telegram(root,self.diario.db,self.motore.db_path)
        self.telegram.prezzi_grafico = lambda simbolo:self.prezzi.get(simbolo)
        self.telegram.osserva = self.motore.prezzo_consegna
        self.capitale,self.costi = self.motore.capitale_costi
        self.versione_mostrata = -1
        self.links = {}
        self.riga = None
        self.posizione = None
        self.stato = tk.StringVar(value="Connessione alle fonti…")
        self.segnale = tk.StringVar()
        self.info = tk.StringVar()
        self.risultati = tk.StringVar()
        self.etichetta_live = tk.StringVar()
        top = ttk.Frame(root,padding=12)
        top.pack(fill="x")
        ttk.Label(top,text="Mercati e notizie",font=("Segoe UI",18,"bold")).pack(side="left")
        ttk.Button(top,text="Demo e CSV Milano",command=self.legacy).pack(side="right")
        ttk.Button(top,text="Collega Alpaca",command=self.collega).pack(side="right",padx=4)
        ttk.Button(top,text="Importo e costi",command=self.parametri).pack(side="right")
        ttk.Button(top,text="Telegram",command=self.telegram.apri).pack(side="right",padx=4)
        ttk.Button(top,text="Groq",command=self.groq.apri).pack(side="right")
        barra_stato = ttk.Frame(root,padding=(12,3))
        barra_stato.pack(fill="x")
        self.refresh = ttk.Button(barra_stato,text="Aggiorna ora",command=self.avvia_scansione)
        self.refresh.pack(side="right")
        self.limite = tk.StringVar()
        self.mostra_limite()
        ttk.Button(barra_stato,textvariable=self.limite,command=self.imposta_limite).pack(side="right",padx=4)
        self.etichetta_momentum = tk.StringVar()
        self.mostra_momentum()
        ttk.Button(barra_stato,textvariable=self.etichetta_momentum,command=self.cambia_momentum).pack(side="right")
        ttk.Label(barra_stato,textvariable=self.stato).pack(side="left")
        ttk.Label(root,textvariable=self.etichetta_live,padding=(12,0)).pack(anchor="w")
        ttk.Label(root,textvariable=self.telegram.stato,padding=(12,0)).pack(anchor="w")
        box = ttk.LabelFrame(root,text="Segnale intraday",padding=10)
        box.pack(fill="x",padx=12,pady=8)
        ttk.Label(box,text="Scegli il segnale da visualizzare").pack(anchor="w")
        self.scelta = ttk.Combobox(box,state="readonly",width=50)
        self.scelta.pack(anchor="w")
        self.scelta.bind("<<ComboboxSelected>>",lambda _:self.pannello(time.time()))
        ttk.Label(box,textvariable=self.segnale,font=("Segoe UI",13,"bold")).pack(anchor="w")
        ttk.Label(box,textvariable=self.info,wraplength=900,justify="left").pack(anchor="w",pady=3)
        riga = ttk.Frame(box)
        riga.pack(fill="x")
        self.bottoni = {}
        for nome,fn in [("Registra acquisto",self.compra),("Ignora",self.ignora),
                        ("Registra vendita",self.vendi),("Leggi la notizia",self.articolo)]:
            w=ttk.Button(riga,text=nome,command=fn)
            w.pack(side="left",padx=(0,5))
            self.bottoni[nome]=w
        tabs = ttk.Notebook(root)
        tabs.pack(fill="both",expand=True,padx=12,pady=8)
        def pagina(titolo):
            f=ttk.Frame(tabs,padding=5)
            tabs.add(f,text=titolo)
            return f
        self.mercato=tabella(pagina("Mercati"),[("Simbolo",85),("Strumento",140),("Tipo",80),
            ("Prezzo",90),("Valuta",55),("Var. seduta",80),("Intraday",65),("Giornaliero",75),
            ("Forza rel.",75),("Ora dato",110),("Stato",150)])
        for s in self.motore.lista:
            self.mercato.insert("","end",iid=s.simbolo,values=(s.simbolo,s.nome,s.tipo,"—","—","—","—","—","—","—","In attesa"))
        self.news=tabella(pagina("Notizie"),[("Pubblicata",105),("Fonte",135),("Tema",140),("Titolo",650)])
        self.news.bind("<Double-1>",lambda e:self.apri(self.links.get(self.news.focus())))
        journal=pagina("Registro")
        ttk.Label(journal,textvariable=self.risultati,padding=4,wraplength=790).pack(anchor="w")
        self.storia=tabella(journal,[("Segnale",110),("Simbolo",90),("Manuale",110),("Riscontro",150),
            ("Prova lorda",95),("Stima €¹",85),("Manuale lordo",110),("Valuta",65),("Regola",125)])
        self.storia.bind("<Double-1>",lambda e:self.dettaglio(self.storia.identify_row(e.y)))
        self.fonti=tabella(pagina("Fonti"),[("Fonte",210),("Ultima lettura",150),("Stato",600)])
        pagina_ai=pagina("Analisi Groq")
        ttk.Label(pagina_ai,textvariable=self.groq.stato).pack(anchor="w")
        self.commenti=tk.Text(pagina_ai,wrap="word",height=6,state="disabled")
        scroll_ai=ttk.Scrollbar(pagina_ai,command=self.commenti.yview)
        scroll_ai.pack(side="right",fill="y")
        self.commenti.configure(yscrollcommand=scroll_ai.set)
        self.commenti.pack(fill="both",expand=True)
        self.testo_ai=None
        pagina_stat=pagina("Statistiche")
        self.stat=tk.Text(pagina_stat,wrap="word",height=6,state="disabled")
        scroll_stat=ttk.Scrollbar(pagina_stat,command=self.stat.yview)
        scroll_stat.pack(side="right",fill="y")
        self.stat.configure(yscrollcommand=scroll_stat.set)
        self.stat.pack(fill="both",expand=True)
        self.testo_stat=None
        self.ultimo_stat=0
        ttk.Label(root,text="Orari locali. ¹ Stima in euro a cambio costante, dopo i costi impostati. Doppio clic su una notizia per leggerla.",
                  padding=(12,4)).pack(anchor="w")
        self.motore.avvia_diretta()
        self.root.protocol("WM_DELETE_WINDOW",self.termina)
        self.tick()
        self.leggi_diretta()

    @property
    def prezzi(self):
        return self.motore.prezzi

    @property
    def lista(self):
        return self.motore.lista

    def termina(self):
        self.motore.ferma()
        self.root.destroy()

    def leggi_diretta(self):
        try:
            adesso=time.time()
            m=self.motore
            m.leggi_diretta(adesso)
            self.etichetta_live.set(f'Prezzi: {m.stati_live["Prezzi"]}   ·   Notizie: {m.stati_live["Notizie"]}')
            for simbolo,tick in m.ultimi_tick.items():
                if not self.mercato.exists(simbolo):
                    continue
                p=self.prezzi.get(simbolo)
                if p and tick.tempo < p.barre[-1][0]+60:
                    continue
                attivo = m.stati_live["Prezzi"]=="stream Yahoo connesso"
                if not attivo:
                    stato="Ultimo tick · disconnesso"
                elif not tick.recente(adesso) or (p and p.ritardo not in (0,None)):
                    stato="Ultimo tick · dato vecchio o ritardato"
                else:
                    stato="Stream · scambio recente"
                self.mercato.set(simbolo,"Prezzo",f"{tick.prezzo:,.4f}")
                self.mercato.set(simbolo,"Ora dato",datetime.fromtimestamp(tick.tempo).strftime("%d/%m %H:%M:%S"))
                self.mercato.set(simbolo,"Stato",stato)
                if tick.valuta:
                    self.mercato.set(simbolo,"Valuta",tick.valuta)
                if tick.variazione is not None:
                    self.mercato.set(simbolo,"Var. seduta",f"{tick.variazione:+.2f}%")
            if m.versione!=self.versione_mostrata:
                self.mostra(adesso)
        except Exception:
            LOG.exception("aggiornamento dei prezzi in diretta")
        finally:
            self.root.after(500,self.leggi_diretta)

    def legacy(self):
        subprocess.Popen([sys.executable,str(BASE/"avvisi.pyw")],cwd=BASE)

    def mostra_limite(self):
        massimo = self.diario.db.execute("SELECT massimo FROM preferenze_avvisi").fetchone()[0]
        self.limite.set(f"Avvisi: {massimo} al giorno" if massimo else "Avvisi: tutti")

    def imposta_limite(self):
        massimo = self.diario.db.execute("SELECT massimo FROM preferenze_avvisi").fetchone()[0]
        n = simpledialog.askinteger("Avvisi giornalieri","Numero massimo di nuovi segnali al giorno (0 = tutti)",
                                    initialvalue=massimo,minvalue=0,maxvalue=2147483647,parent=self.root)
        if n is not None:
            with self.diario.db:
                self.diario.db.execute("UPDATE preferenze_avvisi SET massimo=?",(n,))
            self.mostra_limite()

    def mostra_momentum(self):
        self.etichetta_momentum.set("Momentum: avvisi" if self.diario.momentum_avvisi() else "Momentum: solo registro")

    def cambia_momentum(self):
        attivi = not self.diario.momentum_avvisi()
        if attivi or messagebox.askyesno("Momentum senza notizia",
                "Registrare i segnali momentum senza avvisarli? Le prove simulate continuano.",parent=self.root):
            self.diario.imposta_momentum(attivi)
            self.mostra_momentum()

    def parametri(self):
        x=simpledialog.askfloat("Importo","Capitale ipotetico in euro per i nuovi segnali",
                                initialvalue=self.capitale,minvalue=0.01,parent=self.root)
        if x is None:
            return
        c=simpledialog.askfloat("Costi","Costo totale stimato in euro per acquisto e vendita, inclusi spread e cambio",
                                initialvalue=self.costi,minvalue=0,parent=self.root)
        if c is None:
            return
        extra=self.diario.db.execute("SELECT spese_extra FROM preferenze_avvisi").fetchone()[0]
        extra=simpledialog.askfloat("Confronto lettera/denaro","Commissioni e costo cambio totali in euro, escluso lo spread già nei prezzi",
                                    initialvalue=extra,minvalue=0,parent=self.root)
        from math import isfinite
        if not isfinite(x) or not isfinite(c):
            return
        with self.diario.db:
            self.diario.db.execute("INSERT OR REPLACE INTO parametri VALUES (1,?,?)",(x,c))
            if extra is not None and isfinite(extra):
                self.diario.db.execute("UPDATE preferenze_avvisi SET spese_extra=?",(extra,))
        self.capitale,self.costi=x,c

    def collega(self):
        key=simpledialog.askstring("Dati Alpaca IEX","API Key ID del conto Alpaca Paper",show="*",parent=self.root)
        if not key:
            return
        secret=simpledialog.askstring("Dati Alpaca IEX","Secret Key Alpaca Paper, solo per questa sessione",
                                      show="*",parent=self.root)
        if secret:
            self.motore.imposta_alpaca(key,secret)
            messagebox.showinfo("Alpaca","Connessione al flusso di notizie avviata. Lo stato appare nel monitor. Il denaro IEX viene letto sulle posizioni USA compatibili.")

    def avvia_scansione(self):
        self.motore.avvia_scansione(time.time())
        self.stato_pulsante()

    def stato_pulsante(self):
        occupato=self.motore.occupa
        self.refresh.configure(text="Aggiornamento…" if occupato else "Aggiorna ora")
        self.refresh.state(["disabled" if occupato else "!disabled"])

    def tick(self):
        try:
            adesso=time.time()
            self.motore.passo(adesso)
            if self.motore.versione!=self.versione_mostrata:
                self.mostra(adesso)
            elif not self.motore.prezzi and self.motore.ultimo_stato.startswith("Raccolta interrotta"):
                self.stato.set(self.motore.ultimo_stato)
            self.stato_pulsante()
            self.telegram.aggiorna()
            if self.commenti.winfo_ismapped():
                self.mostra_analisi()
            if self.stat.winfo_ismapped():
                self.mostra_statistiche(adesso)
            self.pannello(adesso)
        except Exception:
            LOG.exception("aggiornamento della finestra")
        finally:
            self.root.after(2000,self.tick)

    def mostra(self,adesso):
        """Ridisegna tabelle e stato con l'ultima scansione del motore."""
        m=self.motore
        self.versione_mostrata=m.versione
        if m.ultima_scansione:
            self.stato.set(f'{ora(m.ultima_scansione)}  ·  {m.ultimo_stato}')
        for tree in (self.mercato,self.fonti):
            tree.delete(*tree.get_children())
        for s in self.lista:
            p=self.prezzi.get(s.simbolo)
            valori=[s.simbolo,s.nome,s.tipo,"—","—","—","—","—","—","—","Fonte indisponibile"]
            if p:
                t,last,_=p.barre[-1]
                delta=(f"{(last/p.precedente-1)*100:+.2f}%" if p.precedente and p.precedente>0 else "—")
                if not p.inizio<=adesso<p.fine:
                    stato="Fuori sessione"
                elif p.fresco(adesso):
                    stato="Barra recente · indicativa"
                else:
                    stato="Ritardato o discontinuo"
                valori=[s.simbolo,s.nome,s.tipo,f"{last:,.4f}",p.valuta,delta,*self.colonne_trend(s,adesso),ora(t+60),stato]
            self.mercato.insert("","end",iid=s.simbolo,values=valori)
        for fonte in sorted(set(m.letture)|set(m.errori_fonti)):
            self.fonti.insert("","end",values=(fonte,ora(m.letture.get(fonte)),m.errori_fonti.get(fonte,"Lettura riuscita")))
        self.news.delete(*self.news.get_children())
        self.links.clear()
        for n in m.notizie[:500]:
            key=self.news.insert("","end",values=(ora(n.quando),n.editore or n.fonte,evento_societario(n.titolo) or categoria(n.titolo),n.titolo))
            self.links[key]=n.url

    def colonne_trend(self,s,adesso):
        if s.tipo not in ("azione","indice"):
            return "—","—","—"
        c=self.motore.contesto(s.simbolo,adesso)
        if not c:
            return "—","—","—"
        i,g,f=c["intraday"],c["giornaliero"],c["forza_relativa"]
        return (trend.FRECCE[i["direzione"]] if i else "—",
                trend.FRECCE[g["direzione"]] if g else "—",
                f"{f*100:+.1f} pt" if f is not None and s.tipo=="azione" else "—")

    def mostra_statistiche(self,adesso):
        if adesso-self.ultimo_stat<10:
            return
        self.ultimo_stat=adesso
        try:
            contenuto=report(self.diario.db)
        except Exception:
            LOG.exception("calcolo delle statistiche")
            contenuto="Statistiche non disponibili: l'errore è nel file monitor.log."
        if contenuto!=self.testo_stat:
            self.testo_stat=contenuto
            posizione=self.stat.yview()[0]
            self.stat.configure(state="normal")
            self.stat.delete("1.0","end")
            self.stat.insert("end",contenuto)
            self.stat.configure(state="disabled")
            self.stat.yview_moveto(posizione)

    def mostra_analisi(self):
        righe=self.diario.db.execute("""SELECT a.*,s.simbolo,s.valuta,s.prezzo AS prezzo_segnale
            FROM groq_analisi a JOIN segnali s ON s.id=a.segnale_id ORDER BY a.id DESC LIMIT 50""")
        blocchi=[]
        for r in righe:
            prezzo=(f'{r["prezzo"]:.4f} alle {ora(r["ora_prezzo"])}' if r["prezzo"] else "indisponibile")
            blocchi.append(f'{ora(r["creata"])} · {r["simbolo"]} · {r["tipo"]} · {r["stato"]}\n'
                f'{json.loads(r["dati"])["titolo_da_analizzare"]}\n'
                f'Segnale {r["prezzo_segnale"]:.4f} {r["valuta"]} · prezzo indicativo alla risposta {prezzo}\n'
                f'{r["risposta"] or ""}')
        contenuto="\n\n".join(blocchi) or "Le analisi dei nuovi segnali appariranno qui dopo il collegamento."
        if contenuto!=self.testo_ai:
            self.testo_ai=contenuto
            self.commenti.configure(state="normal")
            self.commenti.delete("1.0","end")
            self.commenti.insert("end",contenuto)
            self.commenti.configure(state="disabled")

    def avvisa(self,testo):
        if testo.startswith(("Nuovi segnali","Momentum senza notizia")):
            self.scelta.set("")
            self.telegram.aggiorna()
        self.root.title(testo+" | Mercati e notizie")
        self.root.bell()
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(1400,lambda:self.root.attributes("-topmost",False))

    def pannello(self,adesso):
        righe=self.diario.db.execute("SELECT * FROM segnali ORDER BY segnale DESC,id").fetchall()
        oggi=datetime.fromtimestamp(adesso).date().isoformat()
        self.posizione=next((x for x in righe if x["manuale"] in ("aperta","avviso uscita")),None)
        opzioni={f'{ora(x["segnale"])} · {x["simbolo"]} · #{x["id"]}':x for x in righe if
                 (x["giorno"]==oggi and x["avvisato"]) or x==self.posizione}
        if not opzioni and righe:
            x=next((x for x in righe if x["avvisato"]),righe[0])
            opzioni[f'{ora(x["segnale"])} · {x["simbolo"]}']=x
        self.scelta.configure(values=tuple(opzioni))
        if opzioni and self.scelta.get() not in opzioni:
            self.scelta.set(next((k for k,x in opzioni.items() if x["manuale"]=="da valutare"),next(iter(opzioni))))
        r=opzioni.get(self.scelta.get())
        self.riga=r
        stato=r["manuale"] if r else None
        if r:
            self.segnale.set(f'{r["simbolo"]}  ·  {stato}  ·  {ora(r["segnale"])}')
            if r["regola"]==REGOLA_MOMENTUM:
                info=(f'{REGOLA_MOMENTUM} · {r["titolo"]}\nRialzo {r["variazione"]:+.1%}. '
                      f'Riferimento {r["prezzo"]:.4f} {r["valuta"]}. Nessun titolo recente riconosciuto sulla società.')
            else:
                info=(f'{r["titolo"]}\nDal prezzo precedente alla notizia {r["variazione"]:+.1%}, '
                      f'volume {r["volume"]:.1f}×. Riferimento {r["prezzo"]:.4f} {r["valuta"]}.')
            lettura=trend.testo(trend.decodifica(r["contesto"]))
            if lettura:
                info+="\n"+lettura+"."
            if r["acquisto"]:
                info+=f'  Obiettivo {r["acquisto"]*1.05:.4f} · soglia bassa {r["acquisto"]*.99:.4f} {r["valuta"]}.'
            if r["motivo"]:
                info+="  "+r["motivo"]+"."
            if stato=="da valutare":
                info+="  Verifica su Trading 212 strumento, valuta, prezzo e spread."
            if stato in ("aperta","avviso uscita"):
                p=self.prezzi.get(r["simbolo"])
                if not p or not p.fresco(adesso):
                    info+="  Prezzo corrente indisponibile: verifica su Trading 212."
                if self.motore.key and r["valuta"]=="USD":
                    info+="  "+self.motore.iex_stato+"."
            self.info.set(info)
        else:
            self.segnale.set("In attesa di un segnale")
            self.info.set("Servono una notizia societaria recente, una reazione del prezzo e un aumento degli scambi.")
        for k,enabled in zip(self.bottoni,(stato=="da valutare" and self.posizione is None,stato=="da valutare",
                                           stato in ("aperta","avviso uscita"),bool(r))):
            self.bottoni[k].state(["!disabled" if enabled else "disabled"])
        self.storia.delete(*self.storia.get_children())
        conti={regola:dict(stime=[],obiettivi=0,perdite=0,incomplete=0,in_corso=0,concluse=0)
               for regola in (REGOLA,REGOLA_MOMENTUM)}
        for x in righe:
            rendimento=x["uscita"]/x["entrata"]-1 if x["uscita"] and x["entrata"] else None
            manuale=x["vendita"]/x["acquisto"]-1 if x["vendita"] else None
            euro=(rendimento*x["capitale"]-x["costi"] if rendimento is not None and x["costi"] is not None else None)
            c=conti.get(x["regola"])
            if c:
                if rendimento is not None:
                    c["concluse"]+=1
                    c["obiettivi"]+=int(x["prova"]=="Obiettivo +5%")
                    c["perdite"]+=int(rendimento<0)
                    if euro is not None:
                        c["stime"].append(euro)
                elif x["prova"] in ("attesa","in corso"):
                    c["in_corso"]+=1
                else:
                    c["incomplete"]+=1
            self.storia.insert("","end",iid=str(x["id"]),values=(ora(x["segnale"]),x["simbolo"],x["manuale"],x["prova"],
                f"{rendimento:+.2%}" if rendimento is not None else "—",f"{euro:+.2f}" if euro is not None else "—",
                f"{manuale:+.2%}" if manuale is not None else "—",x["valuta"],x["regola"]))
        parti=[]
        for regola,c in conti.items():
            giorni=self.diario.db.execute("SELECT COUNT(*) FROM giorni_regola WHERE regola=?",(regola,)).fetchone()[0]
            testo=(f'{regola} · {giorni} giorni osservati anche parzialmente · {c["concluse"]} prove concluse · '
                   f'{c["obiettivi"]} a obiettivo · {c["perdite"]} in perdita lorda · {c["incomplete"]} incomplete · '
                   f'{c["in_corso"]} in corso')
            if c["concluse"] and len(c["stime"])==c["concluse"] and not (c["incomplete"] or c["in_corso"]):
                testo+=f' · media per candidato dopo i costi stimati {sum(c["stime"])/c["concluse"]:+.2f} €'
            parti.append(testo)
        riepilogo="\n".join(parti)
        esclusi=sum(x["giorno"]==oggi and not x["avvisato"] for x in righe)
        self.risultati.set(riepilogo+f" · Esclusi dal limite oggi: {esclusi}. Doppio clic per prezzi alla consegna e fonte.")

    def dettaglio(self, identificativo):
        if not identificativo:
            return
        r=self.diario.db.execute("SELECT * FROM segnali WHERE id=?",(identificativo,)).fetchone()
        righe=[r["titolo"] or "Titolo indisponibile",
               (f'{REGOLA_MOMENTUM} · rottura alle {orario(r["pubblicata"])} · nessun titolo recente riconosciuto.'
                if r["regola"]==REGOLA_MOMENTUM else
                origine(r) if r["pubblicata"] and r["link"] else "Fonte storica indisponibile."),
               f'Prezzo al segnale {r["prezzo"]:.4f} {r["valuta"]}' if r["prezzo"] else "Prezzo al segnale indisponibile."]
        lettura=trend.testo(trend.decodifica(r["contesto"]))
        righe.append(lettura+" (al segnale)." if lettura else "Lettura del trend non salvata per questo segnale.")
        riscontri={}
        for a in self.diario.db.execute("SELECT * FROM riscontri_avviso WHERE segnale_id=? ORDER BY accettato",(identificativo,)):
            riscontri[a["tipo"]]=a
            q = Riscontro(a["fonte"],a["ora_prezzo"],a["denaro"],a["lettera"],a["ultimo"]) if a["fonte"] else None
            righe.append(f'Telegram ha accettato l’avviso di {a["tipo"]} alle {orario(a["accettato"])}. '
                         +prezzo_avviso(dict(r,tipo=a["tipo"]),q))
            if a["tipo"]=="ingresso" and a["lettera"]:
                if r["acquisto"]:
                    righe.append(f'Acquisto manuale {r["acquisto"]:.4f} ({r["acquisto"]/a["lettera"]-1:+.2%} dalla lettera).')
                if a["bid_uscita"]:
                    rend=a["bid_uscita"]/a["lettera"]-1
                    righe.append(f'Prova dalla consegna · {a["esito"]} · denaro {a["bid_uscita"]:.4f} alle {orario(a["ora_uscita"])} · {rend:+.2%}.')
                    if r["acquisto"] and r["vendita"]:
                        effettivo=r["vendita"]/r["acquisto"]-1
                        righe.append(f'Operazione registrata {effettivo:+.2%} lordi · differenza dalla prova {(effettivo-rend)*100:+.2f} punti percentuali.')
                    if r["spese_extra"] is not None:
                        righe.append(f'Stima netta a cambio costante: {rend*r["capitale"]-r["spese_extra"]:+.2f} €.')
                    else:
                        righe.append("Stima netta indisponibile: spese di commissione e cambio non impostate al segnale.")
                else:
                    righe.append("Prova dalla consegna · "+(a["esito"] or "in corso"))
            if a["tipo"]=="uscita" and a["denaro"] and r["vendita"]:
                righe.append(f'Vendita manuale {r["vendita"]:.4f} ({r["vendita"]/a["denaro"]-1:+.2%} dal denaro).')
        scostamenti=testo_slippage(r,riscontri.get("ingresso"),riscontri.get("uscita"))
        if scostamenti:
            righe.append("Slippage reale\n"+"\n".join(scostamenti))
        win=tk.Toplevel(self.root)
        win.title("Dettaglio segnale · "+r["simbolo"])
        ttk.Label(win,text="\n\n".join(righe),wraplength=660,padding=12).pack()
        ttk.Button(win,text="Apri articolo",command=lambda:self.apri(r["link"])).pack()
        if r["originale"]:
            ttk.Button(win,text="Apri documento ufficiale",command=lambda:self.apri(r["originale"])).pack()

    def prezzo(self,titolo,r):
        val=simpledialog.askstring(titolo,f'{r["simbolo"]} · Prezzo eseguito per azione in {r["valuta"]}',parent=self.root)
        if val is not None:
            try:
                return numero(val)
            except ValueError:
                messagebox.showerror("Prezzo","Inserisci un prezzo positivo nella valuta indicata.")

    def compra(self):
        r=self.riga
        val=self.prezzo("Registra acquisto manuale",r)
        if val and not self.diario.compra(r,val,time.time()):
            messagebox.showinfo("Conferma indisponibile","Segnale scaduto o posizione già registrata. Verifica su Trading 212.")
        self.pannello(time.time())

    def vendi(self):
        r=self.riga
        val=self.prezzo("Registra vendita manuale",r)
        if val:
            self.diario.chiudi(r,val)
        self.pannello(time.time())

    def ignora(self):
        self.diario.ignora(self.riga)
        self.pannello(time.time())

    def articolo(self):
        self.apri(self.riga["link"])

    def apri(self,url):
        if url and url.startswith(("https://","http://")):
            webbrowser.open(url)


if __name__=="__main__":
    registro_log=RotatingFileHandler(BASE/"monitor.log",maxBytes=500_000,backupCount=2,encoding="utf-8")
    registro_log.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    LOG.addHandler(registro_log)
    LOG.setLevel(logging.INFO)
    root=tk.Tk()
    try:
        monitor = Monitor(root)
        if "--telegram" in sys.argv:
            root.after_idle(monitor.telegram.apri)
        if "--groq" in sys.argv:
            root.after_idle(monitor.groq.apri)
        root.mainloop()
    except (OSError,ValueError) as err:
        messagebox.showerror("Avvio monitor",str(err))
