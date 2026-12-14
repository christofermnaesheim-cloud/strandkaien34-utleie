"""Fakturering i Tripletex for Strandkaien 34 AS (nøkkel TRIPLETEX_TOKEN i Railway).

Flyt: plan() viser hva som blir laget (kunde, produkt, beløp) → fakturer() finner eller oppretter kunden, lager
ordre med én linje og gjør den om til faktura uten å sende den. Du sender fakturaen selv fra Tripletex.
betalinger() sjekker utestående beløp på fakturaene og registrerer betalt dato.

Produkter: 3601 «Leie Strandkaien 34, 1. etasje, avgiftspliktig» for bedrifter (har org.nr.),
3600 «… avgiftsfritt» for privatpersoner. Kan overstyres med TRIPLETEX_PRODUKT_BEDRIFT / _PRIVAT.
"""
import base64
import datetime
import json
import os
import urllib.error
import urllib.parse
import urllib.request

B = os.environ.get("TRIPLETEX_URL", "https://tripletex.no/v2")
PRODUKT_BEDRIFT = os.environ.get("TRIPLETEX_PRODUKT_BEDRIFT", "3601")
PRODUKT_PRIVAT = os.environ.get("TRIPLETEX_PRODUKT_PRIVAT", "3600")
FORFALL = int(os.environ.get("TRIPLETEX_FORFALL_DAGER", "14") or 14)


class TripletexFeil(Exception):
    pass


def konfigurert():
    return bool(os.environ.get("TRIPLETEX_TOKEN", "").strip())


class Api:
    def __init__(self):
        tok = os.environ.get("TRIPLETEX_TOKEN", "").strip()
        if not tok:
            raise TripletexFeil("Tripletex er ikke koblet til ennå: legg nøkkelen inn som TRIPLETEX_TOKEN i Railway.")
        forbruker = os.environ.get("TRIPLETEX_CONSUMER_TOKEN", "").strip()
        if forbruker:  # klassisk oppsett med consumer + employee token
            utl = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
            q = urllib.parse.urlencode({"consumerToken": forbruker, "employeeToken": tok, "expirationDate": utl})
            s = self._kall("PUT", f"/token/session/:create?{q}", auth=False)
        else:  # intern API-nøkkel (samme som Boat Adventure)
            s = self._kall("POST", "/token/session/:createFromRefreshToken", {"refreshToken": tok, "ttlSeconds": 900}, auth=False)
        self.h = {"Authorization": "Basic " + base64.b64encode(f"0:{s['value']['token']}".encode()).decode()}

    def _kall(self, metode, sti, body=None, auth=True):
        h = {"Content-Type": "application/json", "Accept": "application/json", **(self.h if auth else {})}
        r = urllib.request.Request(B + sti, data=json.dumps(body).encode() if body is not None else None, headers=h, method=metode)
        try:
            with urllib.request.urlopen(r, timeout=60) as svar:
                raw = svar.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            tekst = e.read()[:800].decode(errors="ignore")
            try:
                j = json.loads(tekst)
                tekst = j.get("message") or tekst
                if j.get("validationMessages"):
                    tekst += " – " + "; ".join(f"{v.get('field') or ''} {v.get('message', '')}".strip() for v in j["validationMessages"])
            except ValueError:
                pass
            if e.code in (401, 403):
                tekst += " (sjekk at nøkkelen har tilgang til kunder, produkter, ordre og faktura)"
            raise TripletexFeil(f"Tripletex svarte {e.code}: {tekst}")
        except urllib.error.URLError as e:
            raise TripletexFeil(f"Fikk ikke kontakt med Tripletex: {e.reason}")

    def get(self, sti, **q):
        return self._kall("GET", sti + ("?" + urllib.parse.urlencode(q) if q else ""))

    # ---------- oppslag ----------
    def produkt(self, nummer):
        v = self.get("/product", productNumber=nummer, fields="id,number,name,vatType(id,percentage)")["values"]
        if not v:
            raise TripletexFeil(f"Fant ikke produkt {nummer} i Tripletex.")
        return v[0]

    def finn_kunde(self, b):
        f = "id,name,organizationNumber,email,invoiceEmail"
        orgnr = "".join(c for c in b.orgnr if c.isdigit())
        if len(orgnr) == 9:
            v = self.get("/customer", organizationNumber=orgnr, isInactive="false", fields=f)["values"]
            if v:
                return v[0], "org.nr."
        if b.epost:
            v = self.get("/customer", email=b.epost, isInactive="false", fields=f)["values"]
            if v:
                return v[0], "e-post"
        v = self.get("/customer", customerName=b.tittel, isInactive="false", fields=f, count=20)["values"]
        v = [k for k in v if k["name"].strip().lower() == b.tittel.strip().lower() and (not orgnr or not k.get("organizationNumber"))]
        if v:
            return v[0], "navn"
        return None, ""


def _pris_tekst(n):
    return f"{n:,.0f}".replace(",", ".")


def _linjetekst(b):
    """Kort tekst – Tripletex setter produktnavnet («Leie Strandkaien 34, 1. etasje …») foran på fakturaen."""
    t = f"{b.dato:%d.%m.%Y}" + (f"–{b.til_dato:%d.%m.%Y}" if b.til_dato and b.til_dato > b.dato else "")
    if b.type_arrangement:
        t += f" ({b.type_arrangement.lower()})"
    return t + ". Inkl. utvask."


def plan(b, api=None):
    """Hva som blir laget i Tripletex. Endrer ingenting."""
    problemer = []
    if not b.pris:
        problemer.append("Bookingen mangler pris.")
    if b.faktura_nr:
        problemer.append(f"Bookingen har allerede fakturanr. {b.faktura_nr}.")
    api = api or Api()
    bedrift = len("".join(c for c in b.orgnr if c.isdigit())) == 9
    kunde, treff = api.finn_kunde(b)
    produkter = {}
    for nr in (PRODUKT_BEDRIFT, PRODUKT_PRIVAT):
        try:
            p = api.produkt(nr)
            produkter[nr] = {"id": p["id"], "nummer": nr, "navn": p["name"], "mva": (p.get("vatType") or {}).get("percentage", 0)}
        except TripletexFeil as e:
            problemer.append(str(e))
    idag = datetime.date.today()
    return {
        "kunde": {"id": kunde["id"], "navn": kunde["name"], "treff": treff, "epost": kunde.get("invoiceEmail") or kunde.get("email") or ""} if kunde else None,
        "nyKunde": None if kunde else {"navn": b.tittel, "orgnr": b.orgnr, "epost": b.epost, "adresse": b.adresse, "privat": not bedrift},
        "produkter": list(produkter.values()), "produkt": PRODUKT_BEDRIFT if bedrift else PRODUKT_PRIVAT,
        "pris": int(b.pris) if b.pris else None, "tekst": _linjetekst(b),
        "fakturadato": idag.isoformat(), "forfall": (idag + datetime.timedelta(days=FORFALL)).isoformat(), "forfallDager": FORFALL,
        "problemer": problemer,
    }


def _adresse(tekst):
    """«Breiflåtveien 18, 4017 Stavanger» → Tripletex-adresse."""
    if not tekst:
        return None
    deler = [d.strip() for d in tekst.split(",") if d.strip()]
    a = {"addressLine1": deler[0] if deler else ""}
    if len(deler) > 1:
        siste = deler[-1].split(" ", 1)
        if siste[0].isdigit() and len(siste[0]) == 4:
            a["postalCode"] = siste[0]
            a["city"] = siste[1] if len(siste) > 1 else ""
        if len(deler) > 2:
            a["addressLine2"] = ", ".join(deler[1:-1])
    return a


def fakturer(b, produktnr, inkl_mva, tekst=None, api=None):
    """Lager kunde (ved behov), ordre og faktura i Tripletex. Faktura sendes ikke. Returnerer dict med id-er og nummer."""
    if not b.pris:
        raise TripletexFeil("Bookingen mangler pris.")
    if b.faktura_nr or b.tripletex_faktura_id:
        raise TripletexFeil(f"Bookingen er allerede fakturert ({b.faktura_nr}).")
    api = api or Api()
    produkt = api.produkt(produktnr)
    kunde, _ = api.finn_kunde(b)
    if not kunde:
        orgnr = "".join(c for c in b.orgnr if c.isdigit())
        ny = {"name": b.tittel, "isCustomer": True, "isPrivateIndividual": len(orgnr) != 9, "language": "NO"}
        if len(orgnr) == 9:
            ny["organizationNumber"] = orgnr
        if b.epost:
            ny["email"] = b.epost
            ny["invoiceEmail"] = b.epost
        if b.telefon:
            ny["phoneNumber"] = b.telefon
        if (adr := _adresse(b.adresse)):
            ny["postalAddress"] = adr
            ny["physicalAddress"] = adr
        kunde = api._kall("POST", "/customer", ny)["value"]
    idag = datetime.date.today()
    linje = {"product": {"id": produkt["id"]}, "count": 1, "description": (tekst or _linjetekst(b))[:250]}
    if produkt.get("vatType"):
        linje["vatType"] = {"id": produkt["vatType"]["id"]}
    linje["unitPriceIncludingVatCurrency" if inkl_mva else "unitPriceExcludingVatCurrency"] = float(b.pris)
    ordre = {
        "customer": {"id": kunde["id"]}, "orderDate": idag.isoformat(), "deliveryDate": b.slutt.isoformat(),
        "invoicesDueIn": FORFALL, "invoicesDueInType": "DAYS", "isPrioritizeAmountsIncludingVat": bool(inkl_mva),
        "orderLines": [linje],
    }
    if b.kontaktperson:
        ordre["yourReference"] = b.kontaktperson[:100]
    o = api._kall("POST", "/order", ordre)["value"]
    q = urllib.parse.urlencode({"invoiceDate": idag.isoformat(), "sendToCustomer": "false"})
    f = api._kall("PUT", f"/order/{o['id']}/:invoice?{q}")["value"]
    return {"kunde_id": kunde["id"], "ordre_id": o["id"], "faktura_id": f["id"],
            "faktura_nr": str(f.get("invoiceNumber") or ""), "belop": f.get("amount")}


def betalinger(faktura_ider, api=None):
    """{faktura_id: utestående} for fakturaene."""
    if not faktura_ider:
        return {}
    api = api or Api()
    ut = {}
    ider = list(faktura_ider)
    for i in range(0, len(ider), 100):
        v = api.get("/invoice", id=",".join(str(x) for x in ider[i:i + 100]), invoiceDateFrom="2000-01-01",
                    invoiceDateTo="2100-01-01", fields="id,invoiceNumber,amount,amountOutstanding", count=100)["values"]
        for f in v:
            ut[f["id"]] = f.get("amountOutstanding")
    return ut


def utestaende(api=None):
    """Sum og antall ubetalte fakturaer i Tripletex (alle, ikke bare de som er laget fra appen)."""
    import datetime as _dt
    api = api or Api()
    sum_, antall, start = 0.0, 0, 0
    til = (_dt.date.today() + _dt.timedelta(days=1)).isoformat()
    while True:
        v = api.get("/invoice", invoiceDateFrom="2000-01-01", invoiceDateTo=til, fields="id,amountOutstanding",
                    **{"from": start, "count": 1000})["values"]
        for f in v:
            rest = float(f.get("amountOutstanding") or 0)
            if rest > 0.5:
                sum_ += rest
                antall += 1
        if len(v) < 1000:
            break
        start += 1000
    return {"sum": round(sum_), "antall": antall}
