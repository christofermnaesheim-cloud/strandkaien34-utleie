"""E-post fra appen via Brevo sitt HTTPS-API (Railway Hobby blokkerer SMTP), samme oppsett som Boat Adventure.

Miljøvariabler: EMAIL_API_KEY (Brevo), EMAIL_FRA (standard «Strandkaien 34 <post@strandkaien34.no>»),
EMAIL_SVAR_TIL (reply-to, standard samme som avsender), EMAIL_KOPI (valgfri blindkopi til deg selv).
"""
import json
import os
import urllib.error
import urllib.request
from email.utils import parseaddr

FRA = os.environ.get("EMAIL_FRA", "Strandkaien 34 <post@strandkaien34.no>")


class EpostFeil(Exception):
    pass


def konfigurert():
    return bool(os.environ.get("EMAIL_API_KEY", "").strip())


def send(til, emne, tekst, html=None, vedlegg=None, svar_til=None, headers=None):
    """vedlegg: liste av (filnavn, bytes). svar_til: Reply-To-adresse. Returnerer Brevo sin messageId."""
    nokkel = os.environ.get("EMAIL_API_KEY", "").strip()
    if not nokkel:
        raise EpostFeil("E-post er ikke satt opp ennå (EMAIL_API_KEY mangler i Railway).")
    navn, adr = parseaddr(FRA)
    svar_navn, svar_adr = parseaddr(svar_til or os.environ.get("EMAIL_SVAR_TIL", FRA))
    if svar_til:
        svar_navn = navn
    body = {"sender": {"email": adr, **({"name": navn} if navn else {})}, "to": [{"email": til}],
            "replyTo": {"email": svar_adr, **({"name": svar_navn} if svar_navn else {})},
            "subject": emne, "textContent": tekst}
    if html:
        body["htmlContent"] = html
    if headers:
        body["headers"] = headers
    if vedlegg:
        import base64
        body["attachment"] = [{"name": n, "content": base64.b64encode(b).decode()} for n, b in vedlegg]
    if os.environ.get("EMAIL_KOPI"):
        body["bcc"] = [{"email": os.environ["EMAIL_KOPI"].strip()}]
    r = urllib.request.Request(os.environ.get("BREVO_URL", "https://api.brevo.com/v3/smtp/email"), data=json.dumps(body).encode(), method="POST",
                               headers={"api-key": nokkel, "accept": "application/json", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=20) as svar:
            return json.loads(svar.read() or b"{}").get("messageId", "")
    except urllib.error.HTTPError as e:
        raise EpostFeil(f"Brevo svarte {e.code}: {e.read()[:300].decode(errors='ignore')}")
    except urllib.error.URLError as e:
        raise EpostFeil(f"Fikk ikke kontakt med Brevo: {e.reason}")


def kladd(til, emne, tekst, html=None, vedlegg=None):
    """En .eml-fil som Outlook (Windows/Mac) åpner som en ny, usendt e-post med vedlegg (X-Unsent: 1)."""
    from email.message import EmailMessage
    from email.policy import SMTP
    m = EmailMessage()
    m["To"] = til
    m["Subject"] = emne
    m["X-Unsent"] = "1"
    m.set_content(tekst)
    if html:
        m.add_alternative(html, subtype="html")
    for navn, data in vedlegg or []:
        m.add_attachment(data, maintype="application", subtype="pdf", filename=navn)
    return m.as_bytes(policy=SMTP)


def brevo(metode, sti, body=None):
    """Enkelt kall mot Brevo-API-et (brukes til oppsett av mottak)."""
    nokkel = os.environ.get("EMAIL_API_KEY", "").strip()
    if not nokkel:
        raise EpostFeil("EMAIL_API_KEY mangler i Railway.")
    r = urllib.request.Request(os.environ.get("BREVO_API", "https://api.brevo.com/v3") + sti, data=json.dumps(body).encode() if body is not None else None,
                               method=metode, headers={"api-key": nokkel, "accept": "application/json", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=20) as svar:
            raw = svar.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise EpostFeil(f"Brevo svarte {e.code}: {e.read()[:300].decode(errors='ignore')}")
    except urllib.error.URLError as e:
        raise EpostFeil(f"Fikk ikke kontakt med Brevo: {e.reason}")
