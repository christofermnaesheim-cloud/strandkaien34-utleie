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


def send(til, emne, tekst, html=None):
    nokkel = os.environ.get("EMAIL_API_KEY", "").strip()
    if not nokkel:
        raise EpostFeil("E-post er ikke satt opp ennå (EMAIL_API_KEY mangler i Railway).")
    navn, adr = parseaddr(FRA)
    svar_navn, svar_adr = parseaddr(os.environ.get("EMAIL_SVAR_TIL", FRA))
    body = {"sender": {"email": adr, **({"name": navn} if navn else {})}, "to": [{"email": til}],
            "replyTo": {"email": svar_adr, **({"name": svar_navn} if svar_navn else {})},
            "subject": emne, "textContent": tekst}
    if html:
        body["htmlContent"] = html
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
