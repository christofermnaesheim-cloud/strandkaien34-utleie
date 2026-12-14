"""Kalendersiden og et lite JSON-API for bookinger. Alt krever innlogging med to-trinns."""
import datetime
import json
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import importer as imp
from . import tripletex as tt
from .helligdager import helligdager
from .models import Booking, Hendelse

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
    return JsonResponse({"sjekket": len(qs), "betalt": betalt})
