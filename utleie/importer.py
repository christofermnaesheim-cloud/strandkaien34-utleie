"""Leser de gamle Excel-kalenderne (ett ark per år, 12 måneder side om side).

Oppsett i arket: rad 1 har «Januar 2026» osv. For måned m (0–11) er kolonne 3m+1 dagen («M 5»),
3m+2 teksten («Navn, 10.000,-») og 3m+3 ukenummeret. Rad 2 = dag 1, rad 3 = dag 2 …
Farge på tekstcellen: rød = bekreftet, grønn = fakturert, gul = intern. Grå er helg/helligdag.
"""
import datetime
import re

import openpyxl

from .helligdager import helligdager
from .models import Booking

MANEDER = ["januar", "februar", "mars", "april", "mai", "juni", "juli", "august",
           "september", "oktober", "november", "desember"]
FARGE_STATUS = {"FFFF0000": Booking.BEKREFTET, "FF00B050": Booking.FAKTURERT, "FFFFFF00": Booking.INTERN}
HELLIG_ORD = {"nyttårsdag", "skjærtorsdag", "langfredag", "påskedag", "arbeidernes dag", "grunnlovsdag",
              "kristi himmelfartsdag", "pinsedag", "juledag", "julaften", "nyttårsaften", "17. mai"}
TYPER = [("konfirmasjon", "Konfirmasjon"), ("barnedåp", "Dåp"), ("dåp", "Dåp"), ("bryllup", "Bryllup"),
         ("bisittelse", "Minnesamvær"), ("minnestund", "Minnesamvær"), ("bursdag", "Bursdag"),
         ("julebord", "Julebord"), ("styremøte", "Møte"), ("møte", "Møte")]
# «10.000,-», «10.000», «4500,-» – men ikke klokkeslett som «1230»
PRIS = re.compile(r"(\d{1,3}(?:[.\s]\d{3})+)(?:\s*,\s*[-–1]*)?|(\d{4,6})\s*,\s*[-–]+")
ETG = re.compile(r"(\d)\s*\.?\s*etg", re.I)


def _aar(ws):
    for c in ws[1]:
        if isinstance(c.value, str):
            m = re.search(r"(20\d\d)", c.value)
            if m:
                return int(m.group(1))
    m = re.search(r"(20\d\d)", ws.title)
    return int(m.group(1)) if m else None


def tolk_tekst(tekst):
    """«Linda Solberg Brattli, 10.000,- konfirmasjon» → (tittel, pris, type, notat)."""
    tekst = " ".join(str(tekst).split())
    pris, tekst_uten, etter = None, tekst, ""
    treff = [m for m in PRIS.finditer(tekst) if 1000 <= int(re.sub(r"\D", "", m.group(1) or m.group(2))) <= 500000]
    if treff:
        pris = sum(int(re.sub(r"\D", "", m.group(1) or m.group(2))) for m in treff)
        tekst_uten = tekst[:treff[0].start()].strip(" ,")
        etter = tekst[treff[0].end():].strip(" ,")
        if len(treff) > 1:
            etter = f"{etter} (pris er summen av beløpene i Excel)".strip()
    typ = ""
    lav = tekst.lower()
    for ord_, navn in TYPER:
        if ord_ in lav:
            typ = navn
            break
    deler = [d.strip() for d in tekst_uten.split(",") if d.strip()]
    tittel = ", ".join(deler) if deler else tekst
    notat = etter
    if typ and notat.lower() == typ.lower():
        notat = ""
    orgnr = ""
    mo = re.search(r"orgnr\.?\s*(\d{9})", notat, re.I)
    if mo:
        orgnr = mo.group(1)
        notat = (notat[:mo.start()] + notat[mo.end():]).strip(" ,")
    return tittel[:200], pris, typ, notat, orgnr


def les_arbeidsbok(fil):
    """Returnerer liste med dict-er (ett per utfylt dato) uten å lagre noe."""
    wb = openpyxl.load_workbook(fil)
    funn = []
    for ws in wb.worksheets:
        aar = _aar(ws)
        if not aar:
            continue
        hellig = helligdager(aar)
        for mnd in range(12):
            tcol = 3 * mnd + 2
            for rad in range(2, 33):
                dag = rad - 1
                try:
                    dato = datetime.date(aar, mnd + 1, dag)
                except ValueError:
                    continue
                c = ws.cell(row=rad, column=tcol)
                if c.value is None or not str(c.value).strip():
                    continue
                tekst = str(c.value).strip()
                lav = tekst.lower()
                if dato in hellig and (any(o in lav for o in HELLIG_ORD) or lav == hellig[dato].lower()):
                    continue  # helligdagsnavn, ikke en booking
                farge = c.fill.fgColor.rgb if c.fill is not None and c.fill.fill_type else None
                status = FARGE_STATUS.get(farge)
                usikker = status is None
                if status is None:
                    status = Booking.FORESPORSEL
                etasjer = set(ETG.findall(lav))
                if "blokkert" in lav or "låst" in lav or "tur operatør" in lav or (etasjer and "1" not in etasjer):
                    status = Booking.INTERN  # blokkering, eget arrangement eller andre etasjer
                tittel, pris, typ, notat, orgnr = tolk_tekst(tekst)
                funn.append({"dato": dato, "tekst": tekst, "tittel": tittel, "pris": pris, "type": typ,
                             "notat": notat, "orgnr": orgnr, "status": status, "usikker": usikker})
    return funn


def slaa_sammen(funn):
    """Samme tekst og farge på dager etter hverandre blir én booking med til-dato."""
    ut = []
    for f in sorted(funn, key=lambda x: x["dato"]):
        if ut and ut[-1]["tekst"] == f["tekst"] and ut[-1]["status"] == f["status"] \
                and ut[-1].get("til", ut[-1]["dato"]) + datetime.timedelta(days=1) == f["dato"]:
            ut[-1]["til"] = f["dato"]
            ut[-1]["dager"] = ut[-1].get("dager", 1) + 1
        else:
            ut.append(dict(f))
    return ut


def importer(fil, bruker=None, idag=None):
    """Lagrer bookinger fra arbeidsboken. Hopper over datoer som allerede har samme tekst."""
    from .models import Hendelse
    idag = idag or datetime.date.today()
    nye, hoppet, usikre, kontroller = 0, 0, [], []
    for f in slaa_sammen(les_arbeidsbok(fil)):
        if Booking.objects.filter(dato=f["dato"], tittel=f["tittel"]).exists():
            hoppet += 1
            continue
        intern = f["status"] == Booking.INTERN
        slutt = f.get("til", f["dato"])
        if intern:
            vask = Booking.VASK_IKKE_BEHOV
        elif slutt < idag:
            vask = Booking.VASK_IKKE_REG  # historikk: vet ikke, ikke varsle
        else:
            vask = Booking.VASK_IKKE_BESTILT
        notat = f["notat"]
        if f.get("dager", 1) > 1 and f["pris"]:
            notat = (notat + f" Excel: «{f['pris']:,}» sto på hver av {f['dager']} dager – kontroller totalpris.".replace(",", ".")).strip()
            kontroller.append(f"{f['dato']:%d.%m}–{slutt:%d.%m.%Y}: {f['tittel']} ({f['dager']} dager, kr {f['pris']:,} per dag i Excel)".replace(",", "."))
        b = Booking.objects.create(
            dato=f["dato"], til_dato=f.get("til"), tittel=f["tittel"], pris=f["pris"], type_arrangement=f["type"],
            orgnr=f["orgnr"], notat=notat, status=f["status"], vask_status=vask, kilde="excel",
            info_sendt=slutt < idag,
        )
        Hendelse.objects.create(booking=b, bruker=bruker, tekst=f"Importert fra Excel: «{f['tekst']}»")
        nye += 1
        if f["usikker"]:
            usikre.append(f"{f['dato']:%d.%m.%Y}: {f['tekst']}")
    return {"nye": nye, "hoppet": hoppet, "usikre": usikre, "kontroller": kontroller}
