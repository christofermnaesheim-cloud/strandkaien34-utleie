"""Kalendersiden og et lite JSON-API for bookinger. Alt krever innlogging med to-trinns."""
import datetime
import json
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import importer as imp
from . import tripletex as tt
from .helligdager import helligdager
from . import henvendelser as hv
from .models import Booking, Hendelse, Henvendelse

STATUS_NAVN = dict(Booking.STATUSER)
VASK_NAVN = dict(Booking.VASK)


def helse(request):
    return HttpResponse("ok", content_type="text/plain")


def beskyttet(api=False):
    """Innlogget og bekreftet med to-trinns. Uten oppsatt to-trinns sendes man til oppsettet."""
    def dek(f):
        @wraps(f)
        @never_cache
        @login_required
        def inner(request, *a, **k):
            if not request.user.is_verified():
                if api:
                    return JsonResponse({"feil": "to-trinns innlogging kreves"}, status=403)
                return redirect("two_factor:setup")
            return f(request, *a, **k)
        return inner
    return dek


@beskyttet()
def app(request):
    return render(request, "utleie/app.html", {"aar": timezone.localdate().year})


def _ut(b):
    return {
        "id": b.id, "dato": b.dato.isoformat(), "til": b.til_dato.isoformat() if b.til_dato else "",
        "tittel": b.tittel, "kontaktperson": b.kontaktperson, "epost": b.epost, "telefon": b.telefon, "orgnr": b.orgnr, "adresse": b.adresse,
        "type": b.type_arrangement, "antall": b.antall, "pris": int(b.pris) if b.pris is not None else None,
        "status": b.status, "notat": b.notat, "info": b.info_sendt,
        "fakturert": b.fakturert_dato.isoformat() if b.fakturert_dato else "", "faktura": b.faktura_nr,
        "betalt": b.betalt_dato.isoformat() if b.betalt_dato else "", "ttFaktura": b.tripletex_faktura_id,
        "vask": b.vask_status, "vaskDato": b.vask_dato.isoformat() if b.vask_dato else "",
        "vaskBestilt": b.vask_bestilt_dato.isoformat() if b.vask_bestilt_dato else "",
        "vaskKost": int(b.vask_kostnad) if b.vask_kostnad is not None else None, "vaskNotat": b.vask_notat,
        "kilde": b.kilde,
    }


def _oppfolging(idag):
    """Det som trenger handling nå: fakturere, bestille vask, sende info."""
    aktive = Booking.objects.filter(status__in=[Booking.BEKREFTET, Booking.FAKTURERT])
    fakturer = aktive.filter(status=Booking.BEKREFTET, dato__lt=idag)
    frem = aktive.filter(dato__gte=idag, dato__lte=idag + datetime.timedelta(days=21))
    vask = frem.filter(vask_status__in=[Booking.VASK_IKKE_BESTILT, Booking.VASK_IKKE_REG])
    vask_uavklart = aktive.filter(dato__lt=idag, dato__gte=idag - datetime.timedelta(days=60), vask_status=Booking.VASK_BESTILT)
    info = frem.filter(info_sendt=False, dato__lte=idag + datetime.timedelta(days=10))
    forespor = Booking.objects.filter(status=Booking.FORESPORSEL, dato__gte=idag)
    ubetalt = Booking.objects.filter(tripletex_faktura_id__isnull=False, betalt_dato__isnull=True,
                                     fakturert_dato__lt=idag - datetime.timedelta(days=tt.FORFALL))
    kort = lambda qs: [{"id": b.id, "dato": b.dato.isoformat(), "tittel": b.tittel, "pris": int(b.pris) if b.pris else None} for b in qs[:30]]
    return {
        "fakturer": kort(fakturer), "vask": kort(vask), "vaskUavklart": kort(vask_uavklart),
        "info": kort(info), "foresporsler": kort(forespor), "ubetalt": kort(ubetalt),
        "nyeHenvendelser": Henvendelse.objects.filter(status=Henvendelse.NY).count(),
    }


@beskyttet(api=True)
def aar(request, aar):
    idag = timezone.localdate()
    start, slutt = datetime.date(aar, 1, 1), datetime.date(aar, 12, 31)
    qs = Booking.objects.exclude(status=Booking.KANSELLERT).filter(
        Q(dato__range=(start, slutt)) | Q(til_dato__range=(start, slutt)))
    hellig = {d.isoformat(): n for d, n in helligdager(aar).items()}
    hellig[f"{aar}-12-24"] = hellig.get(f"{aar}-12-24", "Julaften")
    hellig[f"{aar}-12-31"] = hellig.get(f"{aar}-12-31", "Nyttårsaften")
    return JsonResponse({
        "aar": aar, "idag": idag.isoformat(), "bookinger": [_ut(b) for b in qs],
        "helligdager": hellig, "oppfolging": _oppfolging(idag),
        "statuser": Booking.STATUSER, "vask": Booking.VASK, "tripletex": tt.konfigurert(),
        "bruker": request.user.get_full_name() or request.user.get_username(),
    })


@beskyttet(api=True)
def booking(request, bid):
    b = get_object_or_404(Booking, pk=bid)
    d = _ut(b)
    d["henvendelser"] = [{"id": x.id, "meldinger": x.meldinger.count()} for x in b.henvendelser.all()]
    d["logg"] = [{"tid": timezone.localtime(h.tid).strftime("%d.%m.%Y %H:%M"),
                  "bruker": h.bruker.get_username() if h.bruker else "", "tekst": h.tekst} for h in b.hendelser.all()[:50]]
    return JsonResponse(d)


def _dato(v):
    if not v:
        return None
    return datetime.date.fromisoformat(v)


def _tall(v):
    if v in (None, ""):
        return None
    try:
        return Decimal(str(v).replace(" ", "").replace(".", "").replace(",", "."))
    except InvalidOperation:
        raise ValueError(f"Ugyldig tall: {v}")


FELT = [  # (json-navn, modellfelt, konverter, visningsnavn)
    ("dato", "dato", _dato, "dato"), ("til", "til_dato", _dato, "til dato"), ("tittel", "tittel", str, "leietaker"),
    ("kontaktperson", "kontaktperson", str, "kontaktperson"), ("epost", "epost", str, "e-post"),
    ("telefon", "telefon", str, "telefon"), ("orgnr", "orgnr", str, "org.nr."), ("adresse", "adresse", str, "adresse"), ("type", "type_arrangement", str, "type"),
    ("antall", "antall", lambda v: int(v) if v not in (None, "") else None, "antall"), ("pris", "pris", _tall, "pris"),
    ("status", "status", str, "status"), ("notat", "notat", str, "notat"), ("info", "info_sendt", bool, "S34-info sendt"),
    ("fakturert", "fakturert_dato", _dato, "fakturert dato"), ("faktura", "faktura_nr", str, "fakturanr."),
    ("vask", "vask_status", str, "utvask"), ("vaskDato", "vask_dato", _dato, "vaskedato"),
    ("vaskBestilt", "vask_bestilt_dato", _dato, "vask bestilt"), ("vaskKost", "vask_kostnad", _tall, "vask kostnad"),
    ("vaskNotat", "vask_notat", str, "vask notat"),
]


def _vis(felt, v):
    if felt == "status":
        return STATUS_NAVN.get(v, v)
    if felt == "vask_status":
        return VASK_NAVN.get(v, v)
    if isinstance(v, bool):
        return "ja" if v else "nei"
    if isinstance(v, datetime.date):
        return v.strftime("%d.%m.%Y")
    return "–" if v in (None, "") else str(v)


def _konflikt(b):
    """Andre aktive bookinger som overlapper datoene (intern blokkering teller også)."""
    s, e = b.dato, b.slutt
    qs = Booking.objects.exclude(status=Booking.KANSELLERT).exclude(pk=b.pk).filter(dato__lte=e)
    return [x for x in qs if x.slutt >= s]


@beskyttet(api=True)
@require_POST
def lagre(request):
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"feil": "Ugyldig data"}, status=400)
    bid = data.get("id")
    b = get_object_or_404(Booking, pk=bid) if bid else Booking()
    ny = b.pk is None
    endringer = []
    try:
        for jn, mf, konv, navn in FELT:
            if jn not in data:
                continue
            v = data[jn]
            if konv is str:
                v = str(v or "").strip()
            elif konv is bool:
                v = bool(v)
            else:
                v = konv(v)
            if mf == "status" and v not in STATUS_NAVN:
                raise ValueError("Ukjent status")
            if mf == "vask_status" and v not in VASK_NAVN:
                raise ValueError("Ukjent vaskestatus")
            gammel = getattr(b, mf)
            if gammel != v:
                if not ny:
                    endringer.append(f"{navn}: {_vis(mf, gammel)} → {_vis(mf, v)}")
                setattr(b, mf, v)
    except (ValueError, TypeError) as e:
        return JsonResponse({"feil": str(e) or "Ugyldig verdi"}, status=400)
    if not b.dato or not b.tittel:
        return JsonResponse({"feil": "Dato og leietaker må fylles ut"}, status=400)
    if b.til_dato and b.til_dato < b.dato:
        return JsonResponse({"feil": "Til dato kan ikke være før dato"}, status=400)
    # Automatikk: fakturert dato og vask
    if b.status == Booking.FAKTURERT and not b.fakturert_dato:
        b.fakturert_dato = timezone.localdate()
    if b.vask_status == Booking.VASK_BESTILT and not b.vask_bestilt_dato:
        b.vask_bestilt_dato = timezone.localdate()
    if b.status == Booking.INTERN and ny and "vask" not in data:
        b.vask_status = Booking.VASK_IKKE_BEHOV
    konflikter = [] if b.status in (Booking.KANSELLERT,) else _konflikt(b)
    if konflikter and not data.get("tving"):
        return JsonResponse({"konflikt": [f"{x.dato:%d.%m.%Y} {x.tittel} ({STATUS_NAVN[x.status].lower()})" for x in konflikter]}, status=409)
    with transaction.atomic():
        b.save()
        if ny:
            Hendelse.objects.create(booking=b, bruker=request.user, tekst=f"Opprettet ({STATUS_NAVN[b.status].lower()})")
        elif endringer:
            Hendelse.objects.create(booking=b, bruker=request.user, tekst="; ".join(endringer)[:500])
    return JsonResponse({"ok": True, "id": b.id})


@beskyttet(api=True)
@require_POST
def slett(request):
    data = json.loads(request.body or "{}")
    b = get_object_or_404(Booking, pk=data.get("id"))
    b.delete()
    return JsonResponse({"ok": True})


@beskyttet(api=True)
@require_POST
def importer_excel(request):
    fil = request.FILES.get("fil")
    if not fil or not fil.name.lower().endswith(".xlsx"):
        return JsonResponse({"feil": "Velg en .xlsx-fil"}, status=400)
    try:
        with transaction.atomic():
            r = imp.importer(fil, bruker=request.user, idag=timezone.localdate())
    except Exception as e:  # noqa: BLE001 – vis feilen til brukeren
        return JsonResponse({"feil": f"Kunne ikke lese filen: {e}"}, status=400)
    return JsonResponse(r)


@beskyttet(api=True)
def sok(request):
    q = (request.GET.get("q") or "").strip()
    if len(q) < 2:
        return JsonResponse({"treff": []})
    qs = Booking.objects.filter(Q(tittel__icontains=q) | Q(kontaktperson__icontains=q) | Q(epost__icontains=q) |
                                Q(telefon__icontains=q) | Q(notat__icontains=q)).order_by("-dato")[:40]
    return JsonResponse({"treff": [{"id": b.id, "dato": b.dato.isoformat(), "tittel": b.tittel, "status": b.status,
                                    "pris": int(b.pris) if b.pris else None} for b in qs]})


BRREG = "https://data.brreg.no/enhetsregisteret/api/enheter"


def _enhet(e):
    a = e.get("forretningsadresse") or e.get("postadresse") or {}
    gate = ", ".join(a.get("adresse") or [])
    sted = " ".join(x for x in [a.get("postnummer"), (a.get("poststed") or "").title()] if x)
    varsel = "Konkurs" if e.get("konkurs") else "Under avvikling" if e.get("underAvvikling") or e.get("underTvangsavviklingEllerTvangsopplosning") else "Slettet" if e.get("slettedato") else ""
    return {"navn": e.get("navn", ""), "orgnr": e.get("organisasjonsnummer", ""), "adresse": ", ".join(x for x in [gate, sted] if x),
            "sted": (a.get("poststed") or a.get("kommune") or "").title(), "form": (e.get("organisasjonsform") or {}).get("kode", ""), "varsel": varsel}


@beskyttet(api=True)
def brreg(request):
    """Slår opp i Enhetsregisteret (Brønnøysund). Søk på navn, eller 9 sifre for org.nr."""
    q = (request.GET.get("q") or "").strip()
    nr = q.replace(" ", "")
    if len(q) < 3:
        return JsonResponse({"treff": []})
    nokkel = "brreg:" + urllib.parse.quote(q.lower())
    if (hit := cache.get(nokkel)) is not None:
        return JsonResponse({"treff": hit})
    url = f"{BRREG}/{nr}" if nr.isdigit() and len(nr) == 9 else f"{BRREG}?{urllib.parse.urlencode({'navn': q, 'size': 8})}"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "strandkaien34-utleie"})
        with urllib.request.urlopen(req, timeout=6) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return JsonResponse({"treff": []})
        return JsonResponse({"treff": [], "feil": "Brønnøysund svarer ikke akkurat nå"}, status=502)
    except Exception:  # noqa: BLE001
        return JsonResponse({"treff": [], "feil": "Brønnøysund svarer ikke akkurat nå"}, status=502)
    liste = [d] if "organisasjonsnummer" in d else (d.get("_embedded") or {}).get("enheter", [])
    treff = [_enhet(e) for e in liste]
    cache.set(nokkel, treff, 3600)
    return JsonResponse({"treff": treff})


# ---------------------------------------------------------------- Tripletex
@beskyttet(api=True)
def tt_plan(request, bid):
    b = get_object_or_404(Booking, pk=bid)
    try:
        return JsonResponse(tt.plan(b))
    except tt.TripletexFeil as e:
        return JsonResponse({"feil": str(e)}, status=400)


@beskyttet(api=True)
@require_POST
def tt_fakturer(request):
    d = json.loads(request.body or "{}")
    with transaction.atomic():
        b = get_object_or_404(Booking.objects.select_for_update(), pk=d.get("id"))
        produkt = str(d.get("produkt") or "")
        if produkt not in (tt.PRODUKT_BEDRIFT, tt.PRODUKT_PRIVAT):
            return JsonResponse({"feil": "Ukjent produkt"}, status=400)
        try:
            r = tt.fakturer(b, produkt, bool(d.get("inklMva")), (d.get("tekst") or "").strip() or None)
        except tt.TripletexFeil as e:
            Hendelse.objects.create(booking=b, bruker=request.user, tekst=f"Fakturering i Tripletex feilet: {e}"[:500])
            return JsonResponse({"feil": str(e)}, status=400)
        gammel = b.status
        b.tripletex_kunde_id, b.tripletex_ordre_id, b.tripletex_faktura_id = r["kunde_id"], r["ordre_id"], r["faktura_id"]
        b.faktura_nr, b.fakturert_dato, b.status = r["faktura_nr"], timezone.localdate(), Booking.FAKTURERT
        b.save()
        Hendelse.objects.create(booking=b, bruker=request.user, tekst=(
            f"Faktura {r['faktura_nr']} laget i Tripletex (produkt {produkt}, kr {r['belop']}, ikke sendt til kunden)"
            + (f"; status: {STATUS_NAVN[gammel].lower()} → fakturert" if gammel != Booking.FAKTURERT else ""))[:500])
    cache.delete("tt_utestaende")
    return JsonResponse({"ok": True, **r})


@beskyttet(api=True)
@require_POST
def tt_betalinger(request):
    qs = list(Booking.objects.filter(tripletex_faktura_id__isnull=False, betalt_dato__isnull=True))
    try:
        utest = tt.betalinger([b.tripletex_faktura_id for b in qs])
    except tt.TripletexFeil as e:
        return JsonResponse({"feil": str(e)}, status=400)
    betalt = []
    for b in qs:
        rest = utest.get(b.tripletex_faktura_id)
        if rest is not None and abs(float(rest)) < 0.5:
            b.betalt_dato = timezone.localdate()
            b.save(update_fields=["betalt_dato", "endret"])
            Hendelse.objects.create(booking=b, bruker=request.user, tekst=f"Faktura {b.faktura_nr} er betalt (sjekket mot Tripletex)")
            betalt.append(b.tittel)
    cache.delete("tt_utestaende")
    return JsonResponse({"sjekket": len(qs), "betalt": betalt})


# ---------------------------------------------------------------- Henvendelser
import hmac  # noqa: E402
import os  # noqa: E402


def _h_ut(h, full=False):
    d = {"id": h.id, "mottatt": timezone.localtime(h.mottatt).strftime("%d.%m.%Y %H:%M"), "kilde": h.kilde, "navn": h.navn,
         "epost": h.epost, "telefon": h.telefon, "type": h.type_arrangement, "antall": h.antall,
         "fra": h.dato_fra.isoformat() if h.dato_fra else "", "til": h.dato_til.isoformat() if h.dato_til else "",
         "status": h.status, "booking": h.booking_id,
         "meldinger": h.meldinger.count(), "uleste": h.meldinger.filter(retning="inn", lest=False).count()}
    if full:
        led = hv.ledighet(h)
        har_sendt = h.meldinger.filter(retning="ut").exists()
        if h.svar:
            svar = h.svar
        elif har_sendt:
            fn = hv.fornavn(h.navn)
            svar = (f"Hei {fn}," if fn else "Hei,") + "\n\n\n\n" + hv.SIGNATUR
        else:
            svar = hv.svarutkast(h, led)
        d.update({"melding": h.melding, "ledighet": led, "svar": svar, "emne": hv.emne(h), "harSendt": har_sendt})
    else:
        d["ledig"] = hv.ledighet(h)["status"]
    return d


def _slaa_sammen(h, r, raa):
    """Ny innsending som ligner en eksisterende: ta vare på det som er nytt (melding, tomme felt) i stedet for å miste det."""
    endret = []
    for felt, nokkel in (("navn", "navn"), ("telefon", "telefon"), ("type_arrangement", "type"), ("antall", "antall"), ("dato_til", "dato_til")):
        if r.get(nokkel) and not getattr(h, felt):
            setattr(h, felt, r[nokkel]); endret.append(felt)
    ny = (r.get("melding") or "").strip()
    gammel = (h.melding or "").strip()
    if ny and ny not in gammel:
        h.melding = (gammel + "\n\n" + ny if gammel else ny)[:5000]; endret.append("melding")
    if r.get("type") and h.type_arrangement and r["type"] != h.type_arrangement and r["type"] not in h.melding:
        h.melding = (h.melding + f"\n\n(Ny innsending med type: {r['type']})").strip()[:5000]; endret.append("melding")
    if endret:
        if isinstance(h.raa, dict) and raa:
            h.raa = {**h.raa, "senere_innsending": raa}; endret.append("raa")
        h.save(update_fields=sorted(set(endret)))
    return h


def _lagre_henvendelse(r, kilde, raa):
    # Dobbel innsending (samme kunde og dato innen 30 min) eller samme e-post limt inn to ganger (samme tekst, 7 dager).
    # Avsluttede henvendelser gjenbrukes aldri; da blir det en ny.
    if r["epost"] or r["telefon"]:
        like = Henvendelse.objects.filter(mottatt__gte=timezone.now() - datetime.timedelta(days=7), dato_fra=r["dato_fra"]) \
            .exclude(status=Henvendelse.AVSLUTTET)
        like = like.filter(epost=r["epost"]) if r["epost"] else like.filter(telefon=r["telefon"])
        nylig = timezone.now() - datetime.timedelta(minutes=30)
        for h in like:
            if h.mottatt >= nylig or (r["melding"] and (h.melding or "").strip() == r["melding"].strip()):
                return _slaa_sammen(h, r, raa)
    h = Henvendelse(kilde=kilde, navn=r["navn"], epost=r["epost"], telefon=r["telefon"], type_arrangement=r["type"],
                    antall=r["antall"], dato_fra=r["dato_fra"], dato_til=r["dato_til"], melding=r["melding"], raa=raa)
    h.save()
    return h


@csrf_exempt
@require_POST
def skjema_inn(request):
    """Mottak fra kontaktskjemaet på nettsiden. Krever nøkkelen SKJEMA_NOKKEL (header X-S34-Nokkel eller ?nokkel=)."""
    riktig = os.environ.get("SKJEMA_NOKKEL", "")
    gitt = request.headers.get("X-S34-Nokkel") or request.GET.get("nokkel") or request.POST.get("nokkel") or ""
    if not riktig or not hmac.compare_digest(riktig, gitt):
        return JsonResponse({"feil": "ugyldig nøkkel"}, status=403)
    ip = request.META.get("HTTP_X_FORWARDED_FOR", request.META.get("REMOTE_ADDR", "")).split(",")[0].strip()
    k = f"skjema:{ip}"
    if cache.get(k, 0) >= 30:  # maks 30 per time per IP
        return JsonResponse({"feil": "for mange"}, status=429)
    cache.set(k, cache.get(k, 0) + 1, 3600)
    if "json" in (request.content_type or ""):
        try:
            data = json.loads(request.body or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"feil": "ugyldig JSON"}, status=400)
    else:
        data = {k2: request.POST.get(k2) for k2 in request.POST}
    r = hv.tolk_felt(hv.par_fra_data(data))
    if not (r["navn"] or r["epost"] or r["telefon"]):
        return JsonResponse({"feil": "fant ikke navn, e-post eller telefon i skjemaet"}, status=400)
    data.pop("nokkel", None)
    h = _lagre_henvendelse(r, "skjema", data)
    return JsonResponse({"ok": True, "id": h.id})


@beskyttet(api=True)
def henvendelser(request):
    vis = request.GET.get("vis", "aapne")
    qs = Henvendelse.objects.all()
    if vis == "aapne":
        qs = qs.filter(status__in=[Henvendelse.NY, Henvendelse.BESVART])
    return JsonResponse({"liste": [_h_ut(h) for h in qs[:200]], "statuser": Henvendelse.STATUSER})


@beskyttet(api=True)
def henvendelse(request, hid):
    return JsonResponse(_h_ut(get_object_or_404(Henvendelse, pk=hid), full=True))


@beskyttet(api=True)
@require_POST
def henvendelse_lim_inn(request):
    tekst = json.loads(request.body or "{}").get("tekst", "")
    r = hv.berik_fritekst(hv.tolk_felt(hv.par_fra_tekst(tekst)), tekst)
    if not (r["navn"] or r["epost"] or r["telefon"]):
        return JsonResponse({"feil": "Fant ikke navn, e-post eller telefon i teksten. Lim inn hele e-posten."}, status=400)
    h = _lagre_henvendelse(r, "e-post", {"tekst": tekst[:10000]})
    return JsonResponse({"ok": True, "id": h.id})


@beskyttet(api=True)
@require_POST
def henvendelse_oppdater(request):
    d = json.loads(request.body or "{}")
    h = get_object_or_404(Henvendelse, pk=d.get("id"))
    for jn, mf in [("navn", "navn"), ("epost", "epost"), ("telefon", "telefon"), ("type", "type_arrangement"), ("svar", "svar")]:
        if jn in d:
            setattr(h, mf, str(d[jn] or "").strip())
    if "antall" in d:
        h.antall = int(d["antall"]) if str(d["antall"] or "").isdigit() else None
    for jn, mf in [("fra", "dato_fra"), ("til", "dato_til")]:
        if jn in d:
            setattr(h, mf, _dato(d[jn]))
    if d.get("nyttUtkast"):
        h.svar = ""
    if d.get("status") in dict(Henvendelse.STATUSER):
        h.status = d["status"]
        if h.status == Henvendelse.BESVART and not h.besvart:
            h.besvart = timezone.now()
    h.save()
    return JsonResponse(_h_ut(h, full=True))


@beskyttet(api=True)
@require_POST
def henvendelse_til_booking(request):
    """Lager booking fra henvendelsen (forespørsel/holdt av eller bekreftet) og kobler dem sammen."""
    d = json.loads(request.body or "{}")
    h = get_object_or_404(Henvendelse, pk=d.get("id"))
    status = d.get("status") if d.get("status") in (Booking.FORESPORSEL, Booking.BEKREFTET) else Booking.FORESPORSEL
    if not h.dato_fra:
        return JsonResponse({"feil": "Henvendelsen mangler dato"}, status=400)
    with transaction.atomic():
        b = h.booking
        if b:
            gammel = b.status
            b.status = status
            b.save()
            if gammel != status:
                Hendelse.objects.create(booking=b, bruker=request.user, tekst=f"Status: {STATUS_NAVN[gammel].lower()} → {STATUS_NAVN[status].lower()} (fra henvendelse)")
        else:
            b = Booking.objects.create(
                dato=h.dato_fra, til_dato=h.dato_til if h.dato_til and h.dato_til != h.dato_fra else None, tittel=h.navn or h.epost,
                kontaktperson="", epost=h.epost, telefon=h.telefon, type_arrangement=h.type_arrangement, antall=h.antall,
                pris=hv.STANDARD_PRIS, status=status, kilde="skjema" if h.kilde == "skjema" else "e-post",
                notat=(f"Melding: {h.melding}" if h.melding else "")[:2000])
            Hendelse.objects.create(booking=b, bruker=request.user, tekst=f"Opprettet fra henvendelse mottatt {timezone.localtime(h.mottatt):%d.%m.%Y %H:%M} ({STATUS_NAVN[status].lower()})")
            h.booking = b
        if status == Booking.BEKREFTET:
            h.status = Henvendelse.BOOKET
        h.save()
    return JsonResponse({"ok": True, "booking": b.id})


# ---------------------------------------------------------------- Hjem
MND_KORT = ["jan", "feb", "mar", "apr", "mai", "jun", "jul", "aug", "sep", "okt", "nov", "des"]


@beskyttet(api=True)
def hjem(request):
    idag = timezone.localdate()
    t = timezone.localtime().hour
    hilsen = "God natt" if t < 5 else "God morgen" if t < 10 else "God dag" if t < 17 else "God kveld"
    aktive = Booking.objects.exclude(status=Booking.KANSELLERT)
    kommende = aktive.exclude(status=Booking.INTERN).filter(Q(dato__gte=idag) | Q(til_dato__gte=idag)).order_by("dato")[:6]
    # Fredager og lørdager de neste 10 helgene
    tatt = {}
    slutt = idag + datetime.timedelta(days=75)
    for b in aktive.filter(dato__lte=slutt).filter(Q(dato__gte=idag) | Q(til_dato__gte=idag)):
        d = b.dato
        while d <= b.slutt:
            tatt.setdefault(d, b)
            d += datetime.timedelta(days=1)
    helger = []
    d = idag + datetime.timedelta(days=(4 - idag.weekday()) % 7)
    while len(helger) < 10:
        rad = {"uke": d.isocalendar()[1], "dager": []}
        for dd in (d, d + datetime.timedelta(days=1)):
            b = tatt.get(dd)
            rad["dager"].append({"dato": dd.isoformat(), "ledig": b is None, "tittel": b.tittel if b else "", "status": b.status if b else "", "id": b.id if b else None})
        helger.append(rad)
        d += datetime.timedelta(days=7)
    # Året
    aar_qs = aktive.filter(dato__year=idag.year, status__in=[Booking.BEKREFTET, Booking.FAKTURERT])
    per_mnd = [0] * 12
    for b in aar_qs:
        per_mnd[b.dato.month - 1] += int(b.pris or 0)
    fjor = [0] * 12
    for b in aktive.filter(dato__year=idag.year - 1, status__in=[Booking.BEKREFTET, Booking.FAKTURERT]):
        fjor[b.dato.month - 1] += int(b.pris or 0)
    sum_ = lambda qs: int(sum(b.pris or 0 for b in qs))
    nye = Henvendelse.objects.filter(status=Henvendelse.NY)[:4]
    utest = None
    if tt.konfigurert():
        utest = cache.get("tt_utestaende")
        if utest is None:
            try:
                utest = tt.utestaende()
                cache.set("tt_utestaende", utest, 600)  # 10 minutter
            except tt.TripletexFeil:
                utest = None
    return JsonResponse({
        "idag": idag.isoformat(), "hilsen": hilsen, "navn": request.user.first_name or request.user.get_username().capitalize(),
        "kommende": [{**_ut(b), "dagerTil": (b.dato - idag).days} for b in kommende],
        "helger": helger,
        "aar": {"aar": idag.year, "antall": aar_qs.count(), "sum": sum_(aar_qs),
                "fakturert": sum_(aar_qs.filter(status=Booking.FAKTURERT)),
                "utestaende": utest["sum"] if utest else sum_(Booking.objects.filter(tripletex_faktura_id__isnull=False, betalt_dato__isnull=True)),
                "utestaendeAntall": utest["antall"] if utest else None, "utestaendeKilde": "tripletex" if utest else "appen",
                "hittil": sum_(aar_qs.filter(dato__lte=idag)), "perMnd": per_mnd, "fjor": fjor, "mnd": MND_KORT},
        "henvendelser": {"antall": Henvendelse.objects.filter(status=Henvendelse.NY).count(),
                         "liste": [{"id": h.id, "navn": h.navn or h.epost, "fra": h.dato_fra.isoformat() if h.dato_fra else "",
                                    "type": h.type_arrangement, "ledig": hv.ledighet(h)["status"]} for h in nye]},
        "oppfolging": _oppfolging(idag),
    })


# ---------------------------------------------------------------- Husregler på e-post
from django.templatetags.static import static  # noqa: E402
from django.template.loader import render_to_string  # noqa: E402

from . import epost as ep  # noqa: E402

HUSREGLER = [
    ("Lys", ["Lysbryter med 4 knapper finnes på veggen ved siden av <b>den sorte døren mot gangen</b>",
             "<b>Slå på lys:</b> øverste knapp til venstre", "<b>Dim lys:</b> hold inne nederste knapp til venstre",
             "<b>Døren mot gangen må holdes lukket til enhver tid</b>"]),
    ("Lyd / musikk", ["Bruk <b>tastatur og mus</b> som ligger i baren", "Gå inn på <b>Spotify</b> og trykk <b>«Koble til»</b>",
                      "Velg <b>«Vågen 1–4»</b> eller <b>«2–4»</b> for å koble til Sonos-anlegget",
                      "Volum styres best via Sonos-appen, men kan også styres via Spotify"]),
    ("Rydding og renhold", ["Lokalet vaskes etter avtale og er inkludert i prisen",
                            "For at vask skal kunne gjennomføres må lokalet ryddes før dere går",
                            "Tenk at dere forlater lokalet slik dere fant det – alt dere tar med inn, skal tas med ut"]),
    ("Søppel", ["Det finnes 2 søppeldunker i baren, og søppelposer ligger i nederste skuff i baren",
                "Knyt igjen posene og ta dem med ut på baksiden, hvor det står 3 søppeldunker"]),
    ("Glass og tallerkener", ["Bruker dere glass eller tallerkener, kan dere benytte oppvaskmaskinen på kjøkkenet. Tabletter finnes i skapet ved siden av oppvaskmaskinen, oppi bøtten",
                              "Maskinen bruker normalt 10–15 minutter per vask"]),
    ("Før dere går – sjekkliste", ["Pause musikken", "<b>Ikke</b> slå av skjermer eller PC", "Legg <b>nøkkelen på baren under TV-en</b>",
                                   "Slå av lys", "Dørene låser seg automatisk – sjekk gjerne at døren går i lås"]),
]


def _fornavn(b):
    """Fornavn til hilsen. Firma uten kontaktperson får tom streng («Hei,»)."""
    if b.kontaktperson.strip():
        return b.kontaktperson.split()[0]
    return hv.fornavn(b.tittel, b.orgnr)


def _husregler(request, b):
    fornavn = _fornavn(b)
    mnd = hv.MND
    dato = f"{b.dato.day}. {mnd[b.dato.month - 1]}" + (f"–{b.til_dato.day}. {mnd[b.til_dato.month - 1]}" if b.til_dato and b.til_dato > b.dato else "")
    ctx = {"fornavn": fornavn, "dato": dato, "seksjoner": HUSREGLER, "signatur": hv.SIGNATUR,
           "logo": request.build_absolute_uri(static("utleie/ordmerke-hvit.png"))}
    emne = f"Velkommen til Strandkaien 34 {dato} – praktisk informasjon"
    tekst = render_to_string("utleie/epost/husregler.txt", ctx).replace("Hei ,", "Hei,")
    tekst = tekst.replace("Her er litt praktisk informasjon,", "Her er litt praktisk informasjon (også vedlagt som PDF),")
    html = render_to_string("utleie/epost/husregler.html", ctx).replace("Hei ,", "Hei,")
    html = html.replace("Her er litt praktisk informasjon,", "Her er litt praktisk informasjon (også vedlagt som PDF),")
    return emne, tekst, html


def _husregler_pdf():
    from django.contrib.staticfiles import finders
    sti = finders.find("utleie/Strandkaien34-husregler.pdf")
    if not sti:
        from django.conf import settings
        sti = str(settings.STATIC_ROOT / "utleie" / "Strandkaien34-husregler.pdf")
    with open(sti, "rb") as f:
        return [("Strandkaien34-husregler.pdf", f.read())]


@beskyttet()
def husregler_kladd(request, bid):
    """Laster ned en e-postkladd (.eml) med PDF-vedlegg som åpnes i Outlook. Registrerer S34-info som sendt."""
    from django.http import HttpResponse as _R
    b = get_object_or_404(Booking, pk=bid)
    til = (request.GET.get("til") or b.epost or "").strip()
    emne, tekst, html = _husregler(request, b)
    data = ep.kladd(til, emne, tekst, html, _husregler_pdf())
    if "@" in til:
        if not b.epost:
            b.epost = til
        b.info_sendt = True
        b.save(update_fields=["info_sendt", "epost", "endret"])
        Hendelse.objects.create(booking=b, bruker=request.user, tekst=f"S34-info (husregler) åpnet som e-postkladd med vedlegg til {til}")
    import unicodedata
    from urllib.parse import quote
    navn = "".join(c for c in f"Husregler {b.tittel}" if c.isalnum() or c in " -_")[:60].strip() or "Husregler"
    ascii_navn = unicodedata.normalize("NFKD", navn.replace("ø", "o").replace("Ø", "O").replace("æ", "ae").replace("Æ", "Ae")).encode("ascii", "ignore").decode() or "Husregler"
    r = _R(data, content_type="message/rfc822")
    r["Content-Disposition"] = f"attachment; filename=\"{ascii_navn}.eml\"; filename*=UTF-8''{quote(navn + '.eml')}"
    return r


@beskyttet(api=True)
def husregler_forhand(request, bid):
    b = get_object_or_404(Booking, pk=bid)
    emne, tekst, _ = _husregler(request, b)
    return JsonResponse({"til": b.epost, "emne": emne, "tekst": tekst, "automatisk": ep.konfigurert(), "sendtFor": b.info_sendt})


@beskyttet(api=True)
@require_POST
def husregler_send(request):
    d = json.loads(request.body or "{}")
    b = get_object_or_404(Booking, pk=d.get("id"))
    til = (d.get("til") or b.epost or "").strip()
    if "@" not in til:
        return JsonResponse({"feil": "Legg inn kundens e-postadresse først."}, status=400)
    manuelt = bool(d.get("manuelt"))  # åpnet i eget e-postprogram
    if not manuelt:
        emne, tekst, html = _husregler(request, b)
        try:
            ep.send(til, emne, tekst, html, _husregler_pdf())
        except ep.EpostFeil as e:
            return JsonResponse({"feil": str(e)}, status=400)
    if not b.epost:
        b.epost = til
    b.info_sendt = True
    b.save(update_fields=["info_sendt", "epost", "endret"])
    Hendelse.objects.create(booking=b, bruker=request.user,
                            tekst=f"S34-info (husregler) {'åpnet i e-postprogram til' if manuelt else 'sendt på e-post til'} {til}")
    return JsonResponse({"ok": True})


# ---------------------------------------------------------------- Økonomi
@beskyttet(api=True)
def okonomi(request):
    idag = timezone.localdate()
    aar = int(request.GET.get("aar") or idag.year)
    tellende = [Booking.BEKREFTET, Booking.FAKTURERT]

    def aarsdata(y):
        qs = list(Booking.objects.filter(dato__year=y, status__in=tellende))
        m = [{"antall": 0, "sum": 0, "vask": 0, "dager": 0, "privat": 0, "bedrift": 0} for _ in range(12)]
        for b in qs:
            r = m[b.dato.month - 1]
            pris = int(b.pris or 0)
            r["antall"] += 1
            r["sum"] += pris
            r["vask"] += int(b.vask_kostnad or 0)
            r["dager"] += (b.slutt - b.dato).days + 1
            r["bedrift" if (b.orgnr or hv.fornavn(b.tittel, b.orgnr) == "") else "privat"] += pris
        return qs, m

    qs, mnd = aarsdata(aar)
    qs_f, mnd_f = aarsdata(aar - 1)
    # Sammenlign samme periode i fjor når året pågår
    pagar = aar == idag.year
    grense = idag if pagar else datetime.date(aar, 12, 31)
    try:
        grense_f = grense.replace(year=aar - 1)
    except ValueError:
        grense_f = grense.replace(year=aar - 1, day=28)
    hittil = [b for b in qs if b.dato <= grense]
    hittil_f = [b for b in qs_f if b.dato <= grense_f]
    sum_ = lambda lst: int(sum(b.pris or 0 for b in lst))
    dager_i_perioden = (grense - datetime.date(aar, 1, 1)).days + 1
    utleiedager = sum(min(b.slutt, grense) - b.dato for b in hittil if b.dato <= grense) if False else sum(((min(b.slutt, grense) - b.dato).days + 1) for b in hittil)
    utleiedager_f = sum(((min(b.slutt, grense_f) - b.dato).days + 1) for b in hittil_f)
    fremover = [b for b in qs if b.dato > idag]
    typer, kunder = {}, {}
    for b in qs:
        t = b.type_arrangement or "Ikke oppgitt"
        typer.setdefault(t, [0, 0]); typer[t][0] += 1; typer[t][1] += int(b.pris or 0)
        k = b.tittel.split(",")[0].strip()
        kunder.setdefault(k, [0, 0]); kunder[k][0] += 1; kunder[k][1] += int(b.pris or 0)
    utest = cache.get("tt_utestaende")
    return JsonResponse({
        "aar": aar, "pagar": pagar, "grense": grense.isoformat(), "grenseFjor": grense_f.isoformat(),
        "mnd": mnd, "mndFjor": mnd_f, "mndNavn": MND_KORT,
        "hittil": {"sum": sum_(hittil), "antall": len(hittil), "dager": utleiedager, "periodeDager": dager_i_perioden,
                   "vask": int(sum(b.vask_kostnad or 0 for b in hittil))},
        "hittilFjor": {"sum": sum_(hittil_f), "antall": len(hittil_f), "dager": utleiedager_f},
        "helaar": {"sum": sum_(qs), "antall": len(qs)}, "helaarFjor": {"sum": sum_(qs_f), "antall": len(qs_f)},
        "fremover": {"sum": sum_(fremover), "antall": len(fremover)},
        "fakturert": sum_([b for b in qs if b.status == Booking.FAKTURERT]),
        "ikkeFakturert": sum_([b for b in qs if b.status == Booking.BEKREFTET and b.dato <= idag]),
        "utestaende": utest["sum"] if utest else None,
        "typer": sorted([[k, v[0], v[1]] for k, v in typer.items()], key=lambda x: -x[2]),
        "kunder": sorted([[k, v[0], v[1]] for k, v in kunder.items()], key=lambda x: -x[2])[:10],
        "privat": sum(r["privat"] for r in mnd), "bedrift": sum(r["bedrift"] for r in mnd),
    })


# ---------------------------------------------------------------- Offentlig ledighetskalender
from django.views.decorators.clickjacking import xframe_options_exempt  # noqa: E402


@xframe_options_exempt
def ledig(request):
    """Offentlig side uten innlogging: bare ledig/opptatt de neste 12 månedene. Ingen navn, priser eller detaljer.
    Kan bygges inn på nettsiden (iframe) fra domenene i LEDIG_DOMENER. Slås av med LEDIGHET_AV=1."""
    if os.environ.get("LEDIGHET_AV") == "1":
        return HttpResponse("Ledighetskalenderen er ikke tilgjengelig.", status=404, content_type="text/plain; charset=utf-8")
    idag = timezone.localdate()
    start = idag.replace(day=1)
    slutt_m = (start.month - 1 + 12) % 12 + 1
    slutt = datetime.date(start.year + (start.month - 1 + 12) // 12, slutt_m, 1) - datetime.timedelta(days=1)
    nokkel = f"ledig:{idag.isoformat()}"
    opptatt = cache.get(nokkel)
    if opptatt is None:
        opptatt = set()
        qs = Booking.objects.exclude(status=Booking.KANSELLERT).filter(dato__lte=slutt).filter(Q(dato__gte=start) | Q(til_dato__gte=start))
        for b in qs:
            d = b.dato
            while d <= b.slutt:
                if start <= d <= slutt:
                    opptatt.add(d.isoformat())
                d += datetime.timedelta(days=1)
        opptatt = sorted(opptatt)
        cache.set(nokkel, opptatt, 300)  # 5 minutter
    r = render(request, "utleie/ledig.html", {
        "opptatt": json.dumps(opptatt), "idag": idag.isoformat(), "start": start.isoformat(),
        "innebygd": request.GET.get("innebygd") == "1",
    })
    domener = os.environ.get("LEDIG_DOMENER", "https://selskapslokalstavanger.no https://www.selskapslokalstavanger.no https://strandkaien34.no https://www.strandkaien34.no")
    r["Content-Security-Policy"] = f"frame-ancestors 'self' {domener}"
    r["Cache-Control"] = "public, max-age=300"
    return r


# ---------------------------------------------------------------- E-posttråder
from . import traad  # noqa: E402
from .models import Melding  # noqa: E402


def _melding_ut(m):
    return {"id": m.id, "retning": m.retning, "tid": timezone.localtime(m.tid).strftime("%d.%m.%Y %H:%M"), "fra": m.fra, "til": m.til,
            "emne": m.emne, "tekst": m.tekst, "vedlegg": [v.get("navn") for v in m.vedlegg or []],
            "bruker": m.bruker.get_username() if m.bruker else ""}


@beskyttet(api=True)
def traad_hent(request, hid):
    h = get_object_or_404(Henvendelse, pk=hid)
    meldinger = list(h.meldinger.all())
    h.meldinger.filter(retning=Melding.INN, lest=False).update(lest=True)
    return JsonResponse({"meldinger": [_melding_ut(m) for m in meldinger], "kanSende": ep.konfigurert(),
                         "svaradresse": f"h{h.id}-…@{traad.SVAR_DOMENE}"})


@beskyttet(api=True)
@require_POST
def traad_send(request):
    d = json.loads(request.body or "{}")
    h = get_object_or_404(Henvendelse, pk=d.get("id"))
    tekst = (d.get("tekst") or "").strip()
    if not tekst:
        return JsonResponse({"feil": "Skriv en melding først."}, status=400)
    if d.get("epost"):
        h.epost = d["epost"].strip()
        h.save(update_fields=["epost"])
    emne = (d.get("emne") or "").strip() or hv.emne(h)
    vedlegg = _husregler_pdf() if d.get("husregler") else None
    try:
        traad.send(h, tekst, emne, bruker=request.user, vedlegg=vedlegg)
    except ep.EpostFeil as e:
        return JsonResponse({"feil": str(e)}, status=400)
    if h.booking_id and d.get("husregler"):
        b = h.booking
        b.info_sendt = True
        b.save(update_fields=["info_sendt", "endret"])
        Hendelse.objects.create(booking=b, bruker=request.user, tekst=f"S34-info (husregler) sendt i e-posttråden til {h.epost}")
    return JsonResponse({"ok": True, "henvendelse": _h_ut(h, full=True)})


@csrf_exempt
@require_POST
def epost_inn(request, hemmelig):
    """Mottak fra Brevo inbound parsing. Adressen inneholder en hemmelighet avledet fra SECRET_KEY."""
    if not hmac.compare_digest(hemmelig, traad.inn_hemmelighet()):
        return JsonResponse({"feil": "ukjent"}, status=404)
    try:
        data = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"feil": "ugyldig JSON"}, status=400)
    resultat = []
    for item in data.get("items") or []:
        m, hvordan = traad.ta_imot(item)
        resultat.append(hvordan)
        if m:
            traad.varsle(m, request.build_absolute_uri("/") + f"?henvendelse={m.henvendelse_id}")
    return JsonResponse({"ok": True, "resultat": resultat})


def _inbound_hooks():
    """Brevo svarer 400 «document_not_found» når det ikke finnes noen webhooks – det betyr bare en tom liste."""
    try:
        return ep.brevo("GET", "/webhooks?type=inbound").get("webhooks", [])
    except ep.EpostFeil as e:
        if "document_not_found" in str(e) or "does not exist" in str(e):
            return []
        raise


@beskyttet(api=True)
def epost_status(request):
    url = request.build_absolute_uri(f"/api/epost-inn/{traad.inn_hemmelighet()}/")
    if url.startswith("http://") and not settings.DEBUG:
        url = "https://" + url[7:]
    d = {"apiNokkel": ep.konfigurert(), "fra": ep.FRA, "svarDomene": traad.SVAR_DOMENE,
         "varsel": os.environ.get("VARSEL_EPOST", ""), "mottak": None, "mottakUrl": url.replace(traad.inn_hemmelighet(), "…")}
    if ep.konfigurert():
        try:
            d["mottak"] = any(w.get("url") == url for w in _inbound_hooks())
        except ep.EpostFeil as e:
            d["feil"] = str(e)
    return JsonResponse(d)


@beskyttet(api=True)
@require_POST
def epost_koble(request):
    """Oppretter inbound-webhooken i Brevo for SVAR_DOMENE (én gang)."""
    url = request.build_absolute_uri(f"/api/epost-inn/{traad.inn_hemmelighet()}/")
    if url.startswith("http://") and not settings.DEBUG:
        url = "https://" + url[7:]
    try:
        if any(w.get("url") == url for w in _inbound_hooks()):
            return JsonResponse({"ok": True, "melding": "Mottaket var allerede koblet til."})
        ep.brevo("POST", "/webhooks", {"type": "inbound", "events": ["inboundEmailProcessed"], "url": url,
                                       "domain": traad.SVAR_DOMENE, "description": "Strandkaien 34 utleie – svar fra kunder"})
    except ep.EpostFeil as e:
        return JsonResponse({"feil": str(e)}, status=400)
    return JsonResponse({"ok": True, "melding": f"Mottak koblet til for {traad.SVAR_DOMENE}."})


@beskyttet(api=True)
@require_POST
def epost_test(request):
    til = os.environ.get("VARSEL_EPOST") or request.user.email
    try:
        ep.send(til, "Test fra Strandkaien 34 utleie", "Dette er en test. E-post fra appen fungerer.\n\n" + hv.SIGNATUR)
    except ep.EpostFeil as e:
        return JsonResponse({"feil": str(e)}, status=400)
    return JsonResponse({"ok": True, "melding": f"Test sendt til {til}."})
