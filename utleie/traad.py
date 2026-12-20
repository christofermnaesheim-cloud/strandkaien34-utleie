"""E-posttråder for henvendelser: sende fra appen og ta imot svar via Brevo inbound parsing.

Utgående e-post sendes fra og med svaradresse post@strandkaien34.no. Relevant videresender post@ til
inn@<SVAR_DOMENE>, der Brevo tar imot e-posten og sender den som JSON til /api/epost-inn/<hemmelig>/. Svaret kobles til
riktig henvendelse via adressen, In-Reply-To eller avsenderens e-post (åpne henvendelser siste 90 dager).
E-post som ikke hører til noen tråd blir ny henvendelse.
"""
import datetime
import hashlib
import hmac
import os
import re
import secrets
from email.utils import parseaddr

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import epost as ep
from . import henvendelser as hv
from .models import Henvendelse, Melding

SVAR_DOMENE = os.environ.get("SVAR_DOMENE", "svar.strandkaien34.no")
IGNORER_FRA = ("wordpress@selskapslokalstavanger.no",)  # skjema-e-poster kommer allerede inn via nettsiden


def inn_hemmelighet():
    """Hemmelig del av mottaksadressen (Brevo signerer ikke kallene)."""
    return hmac.new(settings.SECRET_KEY.encode(), b"epost-inn", hashlib.sha256).hexdigest()[:32]


def svaradresse(h):
    if not h.svar_token:
        h.svar_token = secrets.token_hex(4)
        h.save(update_fields=["svar_token"])
    return f"h{h.id}-{h.svar_token}@{SVAR_DOMENE}"


def svar_til(h):
    """Svaradressen kunden ser. Standard post@ (ryddig for kunden); TRAAD_SVARADRESSE=1 gir egen adresse per tråd."""
    if os.environ.get("TRAAD_SVARADRESSE", "").strip() in ("1", "ja", "true"):
        return svaradresse(h)
    return None  # epost.send bruker EMAIL_SVAR_TIL / avsender (post@strandkaien34.no)


def send(h, tekst, emne, bruker=None, vedlegg=None):
    """Sender svar fra appen og lagrer det i tråden."""
    if "@" not in (h.epost or ""):
        raise ep.EpostFeil("Henvendelsen mangler e-postadresse.")
    forrige = h.meldinger.filter(retning=Melding.INN).exclude(message_id="").last()
    headers = {}
    if forrige:
        headers = {"In-Reply-To": forrige.message_id, "References": forrige.message_id}
    html = tekst_til_html(tekst)
    mid = ep.send(h.epost, emne, tekst, html, vedlegg=vedlegg, svar_til=svar_til(h), headers=headers or None)
    m = Melding.objects.create(henvendelse=h, retning=Melding.UT, fra=parseaddr(ep.FRA)[1], til=h.epost, emne=emne, tekst=tekst,
                               vedlegg=[{"navn": n} for n, _ in (vedlegg or [])], message_id=mid or "",
                               in_reply_to=forrige.message_id if forrige else "", bruker=bruker, lest=True)
    if h.status == Henvendelse.NY:
        h.status = Henvendelse.BESVART
    h.besvart = timezone.now()
    h.svar = ""
    h.save(update_fields=["status", "besvart", "svar"])
    return m


def tekst_til_html(tekst):
    """Linjeskift som <p>/<br> i stedet for CSS white-space, som mange e-postprogrammer (Outlook-appen, Gmail) ignorerer."""
    avsnitt = re.split(r"\n\s*\n", (tekst or "").replace("\r\n", "\n").strip())
    stil = "margin:0 0 14px 0"
    deler = [f'<p style="{stil}">' + _esc(a).replace("\n", "<br>\n") + "</p>" for a in avsnitt if a.strip()]
    return ("<div style=\"font-family:-apple-system,'Segoe UI',Roboto,Arial,sans-serif;font-size:15px;line-height:1.5;color:#1b2430\">"
            + "\n".join(deler) + "</div>")


def _esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _adresser(item):
    ut = []
    for felt in ("To", "Cc"):
        for mb in item.get(felt) or []:
            if isinstance(mb, dict) and mb.get("Address"):
                ut.append(mb["Address"].lower())
    for r in item.get("Recipients") or []:
        ut.append((r.get("Address") if isinstance(r, dict) else str(r)).lower())
    return ut


def finn_henvendelse(item):
    """Hvilken henvendelse hører e-posten til? Returnerer (henvendelse eller None, hvordan)."""
    for adr in _adresser(item):
        m = re.match(r"h(\d+)-([0-9a-f]+)@", adr)
        if m:
            h = Henvendelse.objects.filter(pk=int(m.group(1)), svar_token=m.group(2)).first()
            if h:
                return h, "adresse"
    irt = (item.get("InReplyTo") or "").strip()
    if irt:
        mel = Melding.objects.filter(message_id=irt).select_related("henvendelse").first()
        if mel:
            return mel.henvendelse, "in-reply-to"
    fra = ((item.get("From") or {}).get("Address") or "").lower()
    if fra:
        h = Henvendelse.objects.filter(epost__iexact=fra, mottatt__gte=timezone.now() - datetime.timedelta(days=90)) \
            .exclude(status=Henvendelse.AVSLUTTET).order_by("-mottatt").first()
        if h:
            return h, "avsender"
    return None, ""


def ta_imot(item):
    """Behandler én innkommende e-post fra Brevo. Returnerer (melding eller None, beskjed)."""
    fra_mb = item.get("From") or {}
    fra = (fra_mb.get("Address") or "").lower()
    if not fra or fra in IGNORER_FRA:
        return None, "ignorert"
    if float(item.get("SpamScore") or (item.get("Spam") or {}).get("Score") or 0) >= 8:
        return None, "spam"
    mid = (item.get("MessageId") or "").strip()
    if mid and Melding.objects.filter(message_id=mid).exists():
        return None, "duplikat"
    tekst = (item.get("ExtractedMarkdownMessage") or item.get("RawTextBody") or "").strip()
    emne = (item.get("Subject") or "").strip()
    with transaction.atomic():
        h, hvordan = finn_henvendelse(item)
        if not h:
            r = hv.berik_fritekst(hv.tolk_felt(hv.par_fra_tekst(item.get("RawTextBody") or tekst)), item.get("RawTextBody") or tekst)
            h = Henvendelse.objects.create(
                kilde="e-post", navn=r["navn"] or (fra_mb.get("Name") or "").strip() or fra, epost=fra, telefon=r["telefon"],
                type_arrangement=r["type"], antall=r["antall"], dato_fra=r["dato_fra"], dato_til=r["dato_til"],
                melding=(r["melding"] or tekst)[:5000], raa={"emne": emne})
            hvordan = "ny"
        m = Melding.objects.create(
            henvendelse=h, retning=Melding.INN, fra=fra, til=", ".join(_adresser(item))[:254], emne=emne[:300], tekst=tekst,
            signatur=(item.get("ExtractedMarkdownSignature") or "")[:2000], message_id=mid[:300],
            in_reply_to=(item.get("InReplyTo") or "")[:300],
            vedlegg=[{"navn": a.get("Name"), "token": a.get("DownloadToken"), "type": a.get("ContentType")} for a in item.get("Attachments") or []])
        if hvordan != "ny" and h.status in (Henvendelse.BESVART, Henvendelse.AVSLUTTET, Henvendelse.BOOKET):
            h.status = Henvendelse.NY if h.status != Henvendelse.BOOKET else h.status
            h.save(update_fields=["status"])
    return m, hvordan


def varsle(m, lenke):
    """Kort varsel på e-post om nytt svar (til VARSEL_EPOST)."""
    til = os.environ.get("VARSEL_EPOST", "").strip()
    if not til or not ep.konfigurert():
        return
    h = m.henvendelse
    utdrag = (m.tekst or "")[:600]
    tekst = f"Nytt svar fra {h.navn or m.fra} ({m.fra}):\n\n{utdrag}\n\nÅpne i appen: {lenke}\n\nSvar fra appen, så holdes hele tråden samlet."
    try:
        html = ("<div style=\"font-family:-apple-system,'Segoe UI',Roboto,Arial,sans-serif;font-size:15px;line-height:1.5;color:#1b2430\">"
                f"<p>Nytt svar fra <b>{_esc(h.navn or m.fra)}</b> ({_esc(m.fra)}):</p>"
                f"<blockquote style=\"margin:0 0 18px;padding:8px 14px;border-left:3px solid #293B49;background:#f3f5f7\">{_esc(utdrag).replace(chr(10), '<br>')}</blockquote>"
                f"<p><a href=\"{lenke}\" style=\"display:inline-block;background:#293B49;color:#fff;text-decoration:none;padding:10px 18px;border-radius:6px\">Åpne henvendelsen i appen</a></p>"
                "<p style=\"color:#667;font-size:13px\">Svar fra appen, så holdes hele tråden samlet.</p></div>")
        ep.send(til, f"Nytt svar i appen fra {h.navn or m.fra}"[:200], tekst, html)
    except ep.EpostFeil:
        pass
