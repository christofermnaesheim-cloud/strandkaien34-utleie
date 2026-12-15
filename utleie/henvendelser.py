"""Henvendelser fra kontaktskjemaet på nettsiden (WPForms) eller limt inn fra e-post.

- tolk_felt(): gjør om skjemafelt (navn → verdi) til en henvendelse, uansett om de kommer som JSON fra nettsiden,
  som skjemadata eller som tekst limt inn fra e-posten («Navn / Firma», «Telefon», «E-post» …).
- ledighet(): sjekker kalenderen og finner nærmeste ledige datoer.
- svarutkast(): lager et svar i samme stil som Christofér skriver selv.
"""
import datetime
import os
import re
import unicodedata

from django.db.models import Q

from .models import Booking

STANDARD_PRIS = int(os.environ.get("STANDARD_PRIS", "10000") or 10000)
MAKS_SITTENDE = int(os.environ.get("MAKS_SITTENDE", "40") or 40)
SIGNATUR = os.environ.get("SIGNATUR", "Vennlig hilsen / best regards,\nChristofér Næsheim")

FELT = [  # (nøkkel, ord i feltnavnet) – rekkefølgen betyr noe
    ("dato_til", ["til", "datotil", "sluttdato", "to"]),
    ("dato_fra", ["onsketdatofra", "datofra", "dato", "fra", "date"]),
    ("antall", ["antall", "deltak", "gjester", "personer", "guests"]),
    ("type", ["typearrangement", "type", "arrangement", "anledning"]),
    ("epost", ["epost", "email", "mail"]),
    ("telefon", ["telefon", "tlf", "mobil", "phone"]),
    ("navn", ["navnfirma", "navn", "firma", "name"]),
    ("melding", ["melding", "message", "kommentar", "beskjed"]),
]
ETIKETTER = ["Navn / Firma", "Telefon", "E-post", "Type arrangement", "Antall deltakere", "Ønsket dato fra", "til", "Melding"]
STOPP = ["vi er forpliktet til", "jeg godtar lagring", "sent from"]


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s).lower().replace("ø", "o").replace("æ", "ae").replace("å", "a"))
    return re.sub(r"[^a-z0-9]", "", s)


def _felt_for(etikett):
    n = _norm(etikett)
    if not n:
        return None
    for nokkel, ord_ in FELT:
        for o in ord_:
            if (len(o) <= 3 and n == o) or (len(o) > 3 and o in n):
                return nokkel
    return None


def dato(v):
    v = str(v or "").strip()
    for f in ("%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y", "%d/%m/%y", "%m/%d/%Y"):
        try:
            return datetime.datetime.strptime(v[:10], f).date()
        except ValueError:
            continue
    m = re.search(r"(\d{1,2})[./](\d{1,2})[./](\d{2,4})", v)
    if m:
        d, mn, y = map(int, m.groups())
        try:
            return datetime.date(y + 2000 if y < 100 else y, mn, d)
        except ValueError:
            return None
    return None


def tolk_felt(par):
    """par: liste av (etikett, verdi). Returnerer dict med navn, epost, telefon, type, antall, dato_fra, dato_til, melding."""
    ut = {}
    for etikett, verdi in par:
        k = _felt_for(etikett)
        verdi = (str(verdi) if verdi is not None else "").strip()
        if not k or not verdi or k in ut:
            continue
        ut[k] = verdi
    r = {"navn": ut.get("navn", "")[:200], "epost": ut.get("epost", "")[:254], "telefon": ut.get("telefon", "")[:40],
         "type": ut.get("type", "")[:100], "melding": ut.get("melding", "")[:5000],
         "dato_fra": dato(ut.get("dato_fra")), "dato_til": dato(ut.get("dato_til"))}
    m = re.search(r"\d+", ut.get("antall", ""))
    r["antall"] = int(m.group()) if m else None
    if r["dato_til"] and r["dato_fra"] and r["dato_til"] < r["dato_fra"]:
        r["dato_til"] = None
    return r


def par_fra_data(data):
    """Flater ut JSON/skjemadata fra nettsiden til (etikett, verdi)-par.
    Støtter {"felt": [{"navn":…, "verdi":…}]}, WPForms-felt ({"name":…, "value":…}), Elementor (fields[x][title]/[value])
    og vanlige nøkkel/verdi."""
    par = []
    if isinstance(data, dict):
        liste = data.get("felt") or data.get("fields")
        if isinstance(liste, dict):
            liste = list(liste.values())
        if isinstance(liste, list):
            for f in liste:
                if isinstance(f, dict):
                    par.append((f.get("navn") or f.get("name") or f.get("title") or f.get("label") or f.get("id") or "",
                                f.get("verdi") if "verdi" in f else f.get("value", "")))
        elementor = {}
        for k, v in data.items():
            m = re.match(r"fields\[([^\]]+)\]\[(title|value)\]", str(k))
            if m:
                elementor.setdefault(m.group(1), {})[m.group(2)] = v
            elif not isinstance(v, (dict, list)) and k not in ("felt", "fields", "nokkel", "skjema"):
                par.append((k, v))
        for fid, d in elementor.items():
            par.append((d.get("title") or fid, d.get("value", "")))
    return par


def par_fra_tekst(tekst):
    """Tekst limt inn fra e-posten: etikett på én linje, verdi på neste (tomme linjer ignoreres)."""
    linjer = [l.strip() for l in str(tekst).replace("\r", "").split("\n")]
    linjer = [l for l in linjer if l]
    kjente = {_norm(e) for e in ETIKETTER}
    par, i = [], 0
    while i < len(linjer):
        l = linjer[i]
        # «Etikett: verdi» på samme linje
        m = re.match(r"^([^:]{2,30}):\s*(.+)$", l)
        if _norm(l) in kjente:
            verdi = []
            j = i + 1
            while j < len(linjer) and _norm(linjer[j]) not in kjente and not any(s in linjer[j].lower() for s in STOPP):
                verdi.append(linjer[j])
                j += 1
                if _norm(l) != _norm("Melding"):
                    break
            par.append((l, "\n".join(verdi)))
            i = j
        elif m and _felt_for(m.group(1)):
            par.append((m.group(1), m.group(2)))
            i += 1
        else:
            i += 1
    # E-postadresse og telefon som står løst i teksten (vanlig e-post uten skjema)
    if not any(_felt_for(e) == "epost" for e, _ in par):
        m = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", tekst)
        if m:
            par.append(("E-post", m.group()))
    return par


def opptatt(fra, til=None):
    til = til or fra
    qs = Booking.objects.exclude(status=Booking.KANSELLERT).filter(dato__lte=til).filter(Q(til_dato__gte=fra) | Q(til_dato__isnull=True, dato__gte=fra))
    return list(qs)


def ledige_rundt(onsket, antall=3, spenn=28):
    """Nærmeste ledige datoer rundt ønsket dato. Foretrekker samme ukedag, deretter fredag/lørdag."""
    idag = datetime.date.today()
    start, slutt = max(idag + datetime.timedelta(days=1), onsket - datetime.timedelta(days=spenn)), onsket + datetime.timedelta(days=spenn)
    tatt = set()
    for b in Booking.objects.exclude(status=Booking.KANSELLERT).filter(dato__lte=slutt).filter(Q(til_dato__gte=start) | Q(dato__gte=start)):
        d = b.dato
        while d <= b.slutt:
            tatt.add(d)
            d += datetime.timedelta(days=1)
    kand = []
    d = start
    while d <= slutt:
        if d not in tatt and d != onsket:
            prio = 0 if d.weekday() == onsket.weekday() else 1 if d.weekday() in (4, 5) else 2
            kand.append((prio, abs((d - onsket).days), d))
        d += datetime.timedelta(days=1)
    kand.sort()
    return sorted(k[2] for k in kand[:antall])


MND = ["januar", "februar", "mars", "april", "mai", "juni", "juli", "august", "september", "oktober", "november", "desember"]


def _d(d):
    return f"{d.day}.{MND[d.month - 1]}"


def _liste(ds):
    t = [_d(d) for d in ds]
    return t[0] if len(t) == 1 else ", ".join(t[:-1]) + " og " + t[-1]


def ledighet(h):
    if not h.dato_fra:
        return {"status": "ukjent", "opptattAv": [], "forslag": []}
    o = opptatt(h.dato_fra, h.dato_til)
    o = [b for b in o if b.pk != h.booking_id]
    return {"status": "opptatt" if o else "ledig",
            "opptattAv": [f"{b.dato:%d.%m.%Y} {b.tittel} ({dict(Booking.STATUSER)[b.status].lower()})" for b in o],
            "forslag": [d.isoformat() for d in ledige_rundt(h.dato_fra)] if o else []}


FIRMAORD = {"as", "asa", "sa", "ans", "da", "nuf", "ba", "klubb", "lag", "forening", "kommune", "politidistrikt", "politiet",
            "skole", "barnehage", "kirke", "menighet", "selskap", "gruppen", "group", "norge", "norway", "outlet", "senter",
            "håndball", "fotball", "idrettslag", "il", "bk", "fk", "ik", "sk", "turn", "korps", "kor", "russ", "elevråd"}


def fornavn(navn, orgnr=""):
    """Fornavn til «Hei …,». Tom streng for firma, lag og foreninger. «Mina Nybakk / Pizzabakeren» → «Mina»."""
    navn = (navn or "").strip()
    if not navn:
        return ""
    forste = navn.split("/")[0].split(",")[0].strip()
    ord_ = [o.strip(".").lower() for o in forste.split()]
    if orgnr or any(o in FIRMAORD or o.endswith(("klubb", "klubben", "lag", "laget", "forening", "foreningen", "ball")) for o in ord_):
        return ""
    return forste.split()[0] if forste else ""


def svarutkast(h, led=None):
    led = led or ledighet(h)
    fornavn_ = fornavn(h.navn)
    linjer = [f"Hei {fornavn_}," if fornavn_ else "Hei,", ""]
    if led["status"] == "ukjent":
        linjer += ["Takk for henvendelse!", "", "Hvilken dato tenker dere? Så sjekker jeg om lokalet er ledig."]
    elif led["status"] == "ledig":
        dag = _d(h.dato_fra) + (f"–{_d(h.dato_til)}" if h.dato_til and h.dato_til != h.dato_fra else "")
        linjer += ["Takk for henvendelse!", "", f"Lokalet er ledig {dag}."]
        if h.antall and h.antall > MAKS_SITTENDE:
            linjer += ["", f"{h.antall} blir for mange hos oss dersom dere skal ha sitteplass rundt bordet til alle. Skal dere det?",
                       "Om ikke går det fint 🙂"]
        linjer += ["", f"Pris er kr {STANDARD_PRIS:,}".replace(",", ".") + ",- og inkluderer utvask.",
                   "Dere kan bli så lenge dere måtte ønske hos oss, ingen stengetidspunkt.", "",
                   "Hører fra deg 🙂"]
    else:
        linjer += [f"Kjekt dere tar kontakt, men beklager, {_d(h.dato_fra)} er dessverre utleid hos oss."]
        forslag = [datetime.date.fromisoformat(d) for d in led["forslag"]]
        if forslag:
            linjer += ["", f"Det er ledig {_liste(forslag)}, om noen av de datoene kan passe?", "",
                       f"Pris er kr {STANDARD_PRIS:,}".replace(",", ".") + ",- og inkluderer utvask."]
    linjer += ["", SIGNATUR]
    return "\n".join(linjer)


def emne(h):
    return f"Re: Kontaktskjema - {h.navn}-\"{h.type_arrangement}\"" if h.type_arrangement else f"Re: Kontaktskjema - {h.navn}"


MND_TALL = {m: i + 1 for i, m in enumerate(MND)}
MND_TALL.update({m[:3]: i + 1 for i, m in enumerate(MND)})


def berik_fritekst(r, tekst):
    """Fyller inn dato, antall, telefon og type fra vanlig e-posttekst når skjemafeltene mangler."""
    t = tekst or ""
    if not r.get("dato_fra"):
        datoer = []
        for m in re.finditer(r"\b(\d{1,2})[./](\d{1,2})[./](\d{2,4})\b", t):
            d = dato(m.group(0))
            if d:
                datoer.append(d)
        idag = datetime.date.today()
        for m in re.finditer(r"\b(\d{1,2})\.?\s*(" + "|".join(sorted(MND_TALL, key=len, reverse=True)) + r")[a-z]*\.?(?:\s+(\d{4}))?", t.lower()):
            try:
                y = int(m.group(3)) if m.group(3) else idag.year
                d = datetime.date(y, MND_TALL[m.group(2)], int(m.group(1)))
                if not m.group(3) and d < idag:
                    d = d.replace(year=y + 1)
                datoer.append(d)
            except ValueError:
                pass
        if datoer:
            r["dato_fra"] = datoer[0]
            if len(datoer) > 1 and 0 < (datoer[1] - datoer[0]).days <= 3:
                r["dato_til"] = datoer[1]
    if not r.get("antall"):
        m = re.search(r"(\d{1,3})\s*(personer|pers\b|gjester|stk|deltakere|mennesker)", t.lower())
        if m:
            r["antall"] = int(m.group(1))
    if not r.get("telefon"):
        m = re.search(r"(\+47\s?)?\b(\d{3}\s?\d{2}\s?\d{3}|\d{8})\b", t)
        if m:
            r["telefon"] = re.sub(r"\s", "", m.group(0))
    if not r.get("type"):
        for ord_, navn in [("konfirmasjon", "Konfirmasjon"), ("dåp", "Dåp"), ("bryllup", "Bryllup"), ("bursdag", "Bursdag"),
                           ("julebord", "Julebord"), ("minnesamvær", "Minnesamvær"), ("festmiddag", "Festmiddag"), ("møte", "Møte")]:
            if ord_ in t.lower():
                r["type"] = navn
                break
    return r
