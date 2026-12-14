# Strandkaien 34 – utleie av selskapslokalet

Privat webapp for Strandkaien 34 AS. Erstatter Excel-kalenderen for selskapslokalet i 1. etasje.
Django + PostgreSQL, hostet på Railway (samme oppsett som Boat Adventure Drift).

## Hva den gjør (trinn 1)
- **Årskalender som i Excel**: 12 måneder side om side, helg og helligdager grå, ukenummer, sum per måned.
  Farger: oransje = forespørsel / holdt av, rød = bekreftet, grønn = fakturert, gul = intern / blokkert.
- **Klikk på en dato** for å legge inn en booking, eller klikk på en booking for å endre den:
  leietaker, kontaktinfo, type, antall, pris, status, S34-info sendt, faktura og notat.
- **Utvask per booking**: ikke bestilt / bestilt / utført / ikke behov, vaskedato, bestilt dato, kostnad og notat.
- **Oppfølging øverst**: hva som skal faktureres, vask som ikke er bestilt de neste 3 ukene,
  vask som er bestilt men ikke bekreftet utført, S34-info som ikke er sendt og åpne forespørsler.
- **Varsel om dobbeltbooking** før lagring.
- **Logg** på hver booking: hvem endret hva og når.
- **Oppslag i Brønnøysund** når du skriver firmanavn eller org.nr.: fyller ut navn, org.nr. og adresse.
- **Liste-visning** (standard på mobil) og **søk** på navn, e-post, telefon og notat.
- **Import av gamle Excel-kalendere** (meny → Importer Excel-kalender). Trygt å kjøre flere ganger.

## Kommer senere
- **Trinn 2**: kontaktskjemaet på nettsiden sender henvendelser rett inn i appen, ledighet sjekkes automatisk
  og appen lager et svarutkast som godkjennes før det sendes. S34-info sendes automatisk ved bekreftelse.

## Tripletex (trinn 3)
- **Fakturer i Tripletex …** i bookingen: viser først kunde, produkt, beløp med mva og fakturatekst. Etter bekreftelse
  finnes kunden (org.nr. → e-post → navn) eller opprettes, ordren lages og gjøres om til faktura **uten å sendes**.
  Du sender fakturaen selv fra Tripletex. Bookingen blir grønn og får fakturanummeret.
- Produkt velges automatisk: **3601** (avgiftspliktig) når bookingen har org.nr., ellers **3600** (avgiftsfritt). Kan byttes i forhåndsvisningen.
- Forfall 14 dager. «Forfalt, ikke betalt» i oppfølgingen, med knappen **Sjekk Tripletex** som registrerer betalte fakturaer.
- Nøkkelen trenger tilgang til kunder, produkter, ordre, faktura og (lese) innbetalinger. Ikke lønn, bank eller bilag.

## Innlogging
- Alle må bruke to-trinns innlogging (Google Authenticator / Microsoft Authenticator). Oppsettet vises ved første innlogging.
- Kontoen låses i 1 time etter 5 feil passord.
- Flere brukere legges til i **/admin** → Brukere.

## Railway
1. **New Project → Deploy from GitHub repo** → velg dette repoet.
2. **+ New → Database → PostgreSQL** i samme prosjekt.
3. På web-tjenesten → **Variables**:

| Navn | Hva |
|---|---|
| `SECRET_KEY` | Lang tilfeldig streng |
| `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` (referanse til databasen) |
| `ADMIN_BRUKER`, `ADMIN_EPOST`, `ADMIN_PASSORD` | Første bruker (brukes bare når det ikke finnes brukere) |
| `TRIPLETEX_TOKEN` | API-nøkkel fra Tripletex (Selskap → Ansatte → deg → API-tilgang) |
| `TRIPLETEX_PRODUKT_BEDRIFT`, `TRIPLETEX_PRODUKT_PRIVAT`, `TRIPLETEX_FORFALL_DAGER` | Valgfritt. Standard 3601, 3600 og 14 |
| `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` | Bare ved eget domene, f.eks. `utleie.strandkaien34.no` / `https://utleie.strandkaien34.no` |

4. **Settings → Networking → Generate Domain**. Oppstart (`start.sh`): migrate → oppsett → collectstatic → gunicorn.
   Helsesjekk: `/helse/`.

## Kjøre lokalt
```bash
pip install -r requirements.txt
export DEBUG=1            # bruker SQLite lokalt
python manage.py migrate && python manage.py createsuperuser
python manage.py importer_excel Kalender_2026.xlsx Kalender_2027.xlsx
python manage.py runserver
```

## Personvern
Databasen inneholder navn og kontaktinfo for leietakere (behandlingsgrunnlag: avtale / forespørsel fra kunden).
Excel-filer og andre filer med persondata skal aldri legges i repoet (`.gitignore` stopper `*.xlsx` og `*.json`).
