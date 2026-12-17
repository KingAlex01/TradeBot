"""Lettura intraday sulle chiusure complete, con scenari condizionali."""
import io
import re
from datetime import datetime
from math import isfinite
from statistics import mean

from mercati import COMMENTO, positivo


def numero(x):
    return format(x,".6g").replace(".",",")


def storico(prezzi, valuta, fine, ora):
    if (not prezzi or not prezzi.barre or prezzi.valuta!=valuta or prezzi.fine!=fine
            or not prezzi.fresco(ora)):
        return []
    serie=[]
    for t,p,v in prezzi.barre[-60:]:
        if t<prezzi.inizio or t+60>ora or not positivo(p):
            serie.clear()
            continue
        if serie and t!=serie[-1][0]:
            serie.clear()
        serie.append((t+60,p,v))
    return serie


def livelli(serie):
    if len(serie)<12:
        return None
    base=serie[-22:-2]
    chiusure=[p for _,p,_ in base]
    basso,alto=min(chiusure),max(chiusure)
    if basso==alto:
        return None
    precedente,ultima=serie[-2][1],serie[-1][1]
    if ultima>alto:
        schema="Due chiusure sopra la resistenza" if precedente>alto else "Prima chiusura sopra la resistenza"
    elif ultima<basso:
        schema="Due chiusure sotto il supporto" if precedente<basso else "Prima chiusura sotto il supporto"
    elif precedente>alto or precedente<basso:
        schema="Rientro nell’intervallo precedente"
    else:
        schema="Prezzo dentro l’intervallo precedente"
    return basso,alto,schema


def lettura_titolo(titolo):
    incerto = COMMENTO.search(titolo) or re.search(
        r"\b(?:denies|denied|not|never|no longer|without|non|smentisc\w*|smentit\w*|nessun\w*|unconfirmed)\b",titolo,re.I)
    if incerto:
        return "incerto","Il titolo contiene un’ipotesi, una domanda o una negazione."
    favorevole = re.search(
        r"\b(?:raises? (?:its |full.year )?(?:guidance|outlook)|beats? (?:earnings |revenue )?(?:estimates|expectations)|"
        r"(?:wins?|won|secures?|awarded|signs?|signed) (?:a |an |new )?(?:\w+[ -]){0,3}contract|"
        r"(?:alza|rialza|aumenta) (?:la |le )?(?:guidance|stime)|supera le attese|"
        r"(?:si aggiudica|ottiene|firma) (?:un |il )?contratto|(?:wins?|receives?|ottiene) "
        r"(?:FDA |regulatory |l[’'])?(?:approval|approvazione))\b",titolo,re.I)
    sfavorevole = re.search(
        r"\b(?:cuts? (?:its |full.year )?(?:guidance|outlook)|miss(?:es)? (?:earnings |revenue )?(?:estimates|expectations)|"
        r"profit warning|(?:loses?|terminates?|cancels?) (?:a |the )?(?:\w+[ -]){0,2}contract|"
        r"(?:taglia|riduce) (?:la |le )?(?:stime|guidance)|sotto le attese|perde (?:il |un )?contratto|"
        r"(?:revoca|ritira) (?:la |le )?(?:guidance|stime))\b",titolo,re.I)
    if favorevole and sfavorevole:
        return "incerto","Il titolo contiene indicazioni sia favorevoli sia sfavorevoli."
    if favorevole or sfavorevole:
        tono="favorevole" if favorevole else "sfavorevole"
        frase=(favorevole or sfavorevole).group()[:64]
        return tono,f'Nel titolo «{frase}» è un indizio potenzialmente {tono}.'
    return "neutro","Dal titolo non emerge una direzione riconoscibile."


def lettura_scenario(serie, esito, pubblicata, titolo):
    basso,alto,schema=esito
    tono,notizia=lettura_titolo(titolo)
    periodo=serie[-22:]
    volumi=[v for _,_,v in periodo]
    rapporto=None
    if all(isinstance(v,(int,float)) and isfinite(v) and v>=0 for v in volumi):
        base=mean(volumi[:-2])
        if base>0 and all(v>0 for v in volumi[-2:]):
            rapporto=mean(volumi[-2:])/base
    vol=(f'Volume medio delle ultime due barre: {numero(rapporto)}× la media delle {len(periodo)-2} precedenti.'
         if rapporto is not None else "Volume relativo indisponibile.")
    scelta=None
    if pubblicata<serie[0][0]-60 or pubblicata>serie[-2][0]-60:
        motivo="Manca una finestra continua che includa la notizia e due barre intere successive."
    elif tono=="incerto" or rapporto is None:
        motivo="Gli indizi disponibili non bastano a scegliere."
    elif min(serie[-2][1],serie[-1][1])>alto and tono=="favorevole" and rapporto>=1.5:
        scelta="Sopra resistenza"
        motivo=f'Una chiusura a {numero(alto)} o più in basso indebolirebbe questa lettura.'
    elif max(serie[-2][1],serie[-1][1])<basso and tono=="sfavorevole" and rapporto>=1.5:
        scelta="Sotto supporto"
        motivo=f'Una chiusura a {numero(basso)} o più in alto indebolirebbe questa lettura.'
    elif all(basso<=p<=alto for _,p,_ in serie[-2:]) and tono=="neutro" and rapporto<=1:
        scelta="Nel range"
        motivo=f'Una chiusura fuori da {numero(basso)}–{numero(alto)} con volumi in aumento indebolirebbe questa lettura.'
    else:
        motivo="Titolo, ultime due chiusure e volume non danno una conferma concorde."
    dettagli=f'{notizia}\n{schema}. Supporto {numero(basso)}, resistenza {numero(alto)}. {vol}\n{motivo}'
    return scelta,dettagli


def grafico(prezzi,simbolo,valuta,fine,ora,pubblicata,titolo,simulato=False,etichetta="Notizia"):
    png,testo,_=grafico_con_scenario(prezzi,simbolo,valuta,fine,ora,pubblicata,titolo,simulato,etichetta)
    return png,testo


def grafico_con_scenario(prezzi,simbolo,valuta,fine,ora,pubblicata,titolo,simulato=False,etichetta="Notizia"):
    serie=storico(prezzi,valuta,fine,ora)
    if len(serie)<2:
        return None,f"{simbolo} · Grafico indisponibile: servono chiusure consecutive recenti della stessa seduta.",None
    # Backend raster in memoria: nessuna finestra grafica nel thread Telegram.
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.ticker import FuncFormatter, MaxNLocator

    fig=Figure(figsize=(9,6.2),dpi=140,facecolor="white")
    canvas=FigureCanvasAgg(fig)
    assi,vol=fig.subplots(2,1,sharex=True,gridspec_kw={"height_ratios":[3.4,1]})
    fig.subplots_adjust(left=.12,right=.96,top=.81,bottom=.21,hspace=.12)
    ultimo,prezzo,_=serie[-1]
    x=[(t-ultimo)/60 for t,_,_ in serie]
    colore="#204b84"
    assi.plot(x,[p for _,p,_ in serie],color=colore,linewidth=2.3)
    assi.scatter(0,prezzo,color=colore,s=30,zorder=4)
    vol.bar(x,[v for _,_,v in serie],width=.76,color="#6d8dad")
    vol.set_ylabel("Volume")
    vol.set_xlabel("Ora locale del monitor")
    assi.set_ylabel(f"Prezzo ({valuta})")
    for ax in (assi,vol):
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(axis="y",alpha=.18)
        ax.axvline(0,color="#5b6673",linewidth=1)
    if serie[0][0]-60<=pubblicata<=ultimo:
        evento=(pubblicata-ultimo)/60
        assi.axvline(evento,color="#774285",linestyle=":",linewidth=1.6)
        assi.text(evento,.97," "+etichetta,transform=assi.get_xaxis_transform(),va="top",color="#774285")
    esito=livelli(serie)
    minuti=min(10,int((fine-ultimo)//60))
    ora_dato=datetime.fromtimestamp(ultimo).strftime("%d/%m/%Y %H:%M")
    nome=("SIMULAZIONE · " if simulato else "")+simbolo
    fig.text(.12,.94,nome,fontsize=19,weight="bold",color="#19334f")
    fig.text(.12,.876,f"{ora_dato}  ·  Ultima chiusura {numero(prezzo)} {valuta}",fontsize=12)
    righe=[f'{nome} · {titolo[:180]}',f'Chiusura delle {ora_dato} (ora locale): {numero(prezzo)} {valuta}.']
    previsione=None
    if esito:
        basso,alto,schema=esito
        ampiezza=alto-basso
        n=min(20,len(serie)-2)
        scelta,dettagli=lettura_scenario(serie,esito,pubblicata,titolo)
        if minuti>0:
            termine=fine-300
            verdetto=f'Ipotesi prevalente: {scelta.lower()}.' if scelta else 'Nessuna ipotesi prevalente.'
            righe.insert(1,verdetto+" Lettura qualitativa.")
            if ultimo<termine and ora<termine:
                orario=datetime.fromtimestamp(termine).strftime("%H:%M")
                righe.append(f'Verifica di seduta sulla chiusura del minuto delle {orario} (ora locale).')
                if not simulato:
                    previsione=(ultimo,termine,basso,alto,scelta)
        righe.append(dettagli)
        for livello in (basso,alto):
            assi.hlines(livello,x[-n-2],minuti,linestyles=":",colors="#7c8793",linewidth=1)
        if minuti>0:
            assi.axvspan(0,minuti,color="#f2f4f7")
            vol.axvspan(0,minuti,color="#f2f4f7")
            # Percorsi illustrativi. L'ampiezza è presa dal range, senza probabilità o fit predittivo.
            scenari=[(max(alto,prezzo)+ampiezza*.5,"#087a65","Sopra resistenza"),
                     ((alto+basso)/2,"#626b77","Nel range"),
                     (max(min(basso,prezzo)*.01,min(basso,prezzo)-ampiezza*.5),"#ab4735","Sotto supporto")]
            for arrivo,colore_linea,etichetta in scenari:
                prevale=etichetta==scelta
                assi.plot([0,minuti],[prezzo,arrivo],"--",color=colore_linea,linewidth=3 if prevale else 1.7,
                          label=etichetta+(" (prevalente)" if prevale else ""))
            fig.legend(loc="lower left",bbox_to_anchor=(.11,.056),ncol=3,frameon=False,fontsize=9)
            fig.text(.12,.035,"Tratteggi: esempi condizionali a "+str(minuti)+" min. Nessuna probabilità stimata.",fontsize=9)
    else:
        righe.append("Livelli e scenari indisponibili: servono almeno 12 chiusure consecutive e un intervallo di prezzi misurabile.")
    if pubblicata>ultimo:
        righe.append("La notizia è successiva all’ultima chiusura disponibile.")
    elif pubblicata<serie[0][0]-60:
        righe.append("La pubblicazione precede il periodo visualizzato.")
    vol.xaxis.set_major_locator(MaxNLocator(nbins=7,integer=True))
    vol.xaxis.set_major_formatter(FuncFormatter(lambda m,_:datetime.fromtimestamp(ultimo+60*m).strftime("%H:%M")))
    assi.yaxis.set_major_formatter(FuncFormatter(lambda y,_:numero(y)))
    vol.set_xlim(x[0]-1,minuti+.5 if esito and minuti>0 else .7)
    buf=io.BytesIO()
    canvas.print_png(buf)
    return buf.getvalue(),"\n".join(righe),previsione
