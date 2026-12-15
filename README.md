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

## Henvendelser (trinn 2)
- Fanen **Henvendelser**: skjemaet på nettsiden (WPForms) sender hver innsending til `POST /api/skjema/`
  med nøkkelen `SKJEMA_NOKKEL` (header `X-S34-Nokkel`). Andre e-poster limes inn med **+ Lim inn e-post**.
- Hver henvendelse viser om datoen er ledig, nærmeste ledige datoer og et **svarutkast** i Christoférs stil
  (pris, utvask, ingen stengetid, sitteplass over `MAKS_SITTENDE`). **Åpne i e-post** åpner svaret i Outlook.
- **Hold av dato** / **Bekreft booking** lager bookingen direkte fra henvendelsen.
- Dobbel innsending (samme e-post og dato innen 7 dager) blir ikke lagt inn to ganger.

## Tripletex (trinn 3)
- **Fakturer i Tripletex …** i bookingen: viser først kunde, produkt, beløp med mva og fakturatekst. Etter bekreftelse
  finnes kunden (org.nr. → e-post → navn) eller opprettes, ordren lages og gjøres om til faktura **uten å sendes**.
  Du sender fakturaen selv fra Tripletex. Bookingen blir grønn og får fakturanummeret.
- Produkt velges automatisk: **3601** (avgiftspliktig) når bookingen har org.nr., ellers **3600** (avgiftsfritt). Kan byttes i forhåndsvisningen.
- Forfall 14 dager. «Forfalt, ikke betalt» i oppfølgingen, med knappen **Sjekk Tripletex** som registrerer betalte fakturaer.
- Nøkkelen trenger tilgang til kunder, produkter, ordre, faktura og (lese) innbetalinger. Ikke lønn, bank eller bilag.

## Offentlig ledighetskalender
- `/ledig/` – uten innlogging. Viser bare ledig/opptatt de neste 12 månedene (bekreftet, fakturert, forespørsel og intern = opptatt).
  Ingen navn, priser eller detaljer. Oppdateres hvert 5. minutt.
- `/ledig/?innebygd=1` – uten topptekst, for innbygging på nettsiden (iframe). Tillatte domener styres med `LEDIG_DOMENER`.
- Slås av med `LEDIGHET_AV=1`.

## Økonomi
- Fanen **Økonomi** (følger året øverst): omsetning, antall utleier, snittpris og belegg hittil i år mot samme periode i fjor,
  omsetning og antall per måned mot fjoråret, akkumulert omsetning, tabell måned for måned (last ned CSV), største kunder,
  type arrangement og status for fakturering.
- Omsetning = bekreftede og fakturerte bookinger fordelt på startdato, med beløpet som er lagt inn i bookingen.

## E-posttråder (svar fra appen)
- I hver henvendelse vises hele tråden. **Send** sender svaret fra post@strandkaien34.no via Brevo (valgfritt med husregler-PDF),
  med svaradresse `h<id>-<token>@svar.strandkaien34.no`.
- Kundens svar tas imot av Brevo (inbound parsing på `SVAR_DOMENE`, MX → inbound1/inbound2.sendinblue.com) og sendes til
  `/api/epost-inn/<hemmelighet>/` (hemmeligheten er avledet fra SECRET_KEY). Svaret legges i riktig tråd (adresse → In-Reply-To →
  avsender), henvendelsen blir «Ny» igjen og det sendes et varsel til `VARSEL_EPOST`. Ukjent e-post blir ny henvendelse.
- Meny → **E-post-oppsett**: status, **Koble til mottak av svar** (oppretter webhook i Brevo) og **Send test til meg**.

## Husregler på e-post
- Knappen **✉ Send husregler …** i bookingen viser e-posten (personlig hilsen, dato og husreglene fra «S34 info ved leie»).
- **Åpne i Outlook med vedlegg** laster ned en e-postkladd (.eml med `X-Unsent: 1`) som Outlook åpner som ny e-post med
  mottaker, tekst og `Strandkaien34-husregler.pdf` vedlagt. **Kun tekst** åpner en vanlig e-postlenke (mobil). Begge haker av for S34-info.
- Teksten ligger i `utleie/views.py` (HUSREGLER) og `utleie/templates/utleie/epost/husregler.txt`; PDF-en i `utleie/static/utleie/`.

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
| `SKJEMA_NOKKEL` | Hemmelig nøkkel som nettsiden sender med henvendelser |
| `STANDARD_PRIS`, `MAKS_SITTENDE` | Valgfritt. Pris i svarutkast (10000) og antall før spørsmål om sitteplass (40) |
| `EMAIL_API_KEY` | Brevo API-nøkkel (egen Brevo-konto for Strandkaien 34) – sending og mottak av e-post |
| `VARSEL_EPOST` | Din e-post for varsel når en kunde svarer |
| `SVAR_DOMENE`, `EMAIL_FRA` | Valgfritt. Standard `svar.strandkaien34.no` og «Strandkaien 34 <post@strandkaien34.no>» |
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
