"""Tabeller for utleie av selskapslokalet i 1. etasje på Strandkaien 34."""
from django.conf import settings
from django.db import models


class Booking(models.Model):
    FORESPORSEL, BEKREFTET, FAKTURERT, INTERN, KANSELLERT = "foresporsel", "bekreftet", "fakturert", "intern", "kansellert"
    STATUSER = [
        (FORESPORSEL, "Forespørsel / holdt av"),
        (BEKREFTET, "Bekreftet"),
        (FAKTURERT, "Fakturert"),
        (INTERN, "Intern / blokkert"),
        (KANSELLERT, "Kansellert"),
    ]
    VASK_IKKE_REG, VASK_IKKE_BESTILT, VASK_BESTILT, VASK_UTFORT, VASK_IKKE_BEHOV = "", "ikke_bestilt", "bestilt", "utfort", "ikke_behov"
    VASK = [
        (VASK_IKKE_REG, "Ikke registrert"),
        (VASK_IKKE_BESTILT, "Ikke bestilt"),
        (VASK_BESTILT, "Bestilt"),
        (VASK_UTFORT, "Utført"),
        (VASK_IKKE_BEHOV, "Ikke behov"),
    ]

    dato = models.DateField("Dato", db_index=True)
    til_dato = models.DateField("Til dato", null=True, blank=True, help_text="Bare hvis leien går over flere dager")
    tittel = models.CharField("Leietaker / firma", max_length=200)
    kontaktperson = models.CharField(max_length=200, blank=True)
    epost = models.EmailField("E-post", blank=True)
    telefon = models.CharField(max_length=40, blank=True)
    orgnr = models.CharField("Org.nr.", max_length=20, blank=True)
    adresse = models.CharField("Adresse", max_length=300, blank=True)
    type_arrangement = models.CharField("Type arrangement", max_length=100, blank=True)
    antall = models.PositiveIntegerField("Antall gjester", null=True, blank=True)
    pris = models.DecimalField("Pris (kr)", max_digits=10, decimal_places=0, null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUSER, default=FORESPORSEL, db_index=True)
    notat = models.TextField(blank=True)

    info_sendt = models.BooleanField("S34-info sendt", default=False)
    fakturert_dato = models.DateField(null=True, blank=True)
    faktura_nr = models.CharField("Fakturanr. (Tripletex)", max_length=40, blank=True)
    betalt_dato = models.DateField("Betalt dato", null=True, blank=True)
    tripletex_kunde_id = models.BigIntegerField(null=True, blank=True, editable=False)
    tripletex_ordre_id = models.BigIntegerField(null=True, blank=True, editable=False)
    tripletex_faktura_id = models.BigIntegerField(null=True, blank=True, editable=False)

    vask_status = models.CharField("Utvask", max_length=20, choices=VASK, default=VASK_IKKE_BESTILT, blank=True)
    vask_dato = models.DateField("Vaskes dato", null=True, blank=True)
    vask_bestilt_dato = models.DateField("Vask bestilt dato", null=True, blank=True)
    vask_kostnad = models.DecimalField("Vask kostnad (kr)", max_digits=10, decimal_places=0, null=True, blank=True)
    vask_notat = models.CharField("Vask notat", max_length=300, blank=True)

    kilde = models.CharField(max_length=20, default="manuell", editable=False)  # manuell | excel | skjema
    opprettet = models.DateTimeField(auto_now_add=True)
    endret = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["dato", "id"]
        verbose_name = "booking"
        verbose_name_plural = "bookinger"

    def __str__(self):
        return f"{self.dato:%d.%m.%Y} {self.tittel}"

    @property
    def slutt(self):
        return self.til_dato if self.til_dato and self.til_dato > self.dato else self.dato


class Hendelse(models.Model):
    """Logg over hva som er gjort med en booking (opprettet, status endret, vask bestilt …)."""
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="hendelser")
    tid = models.DateTimeField(auto_now_add=True)
    bruker = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    tekst = models.CharField(max_length=500)

    class Meta:
        ordering = ["-tid"]
        verbose_name_plural = "hendelser"

    def __str__(self):
        return self.tekst


class Henvendelse(models.Model):
    """Forespørsel fra kontaktskjemaet på nettsiden, eller limt inn fra e-post."""
    NY, BESVART, BOOKET, AVSLUTTET = "ny", "besvart", "booket", "avsluttet"
    STATUSER = [(NY, "Ny"), (BESVART, "Besvart"), (BOOKET, "Booket"), (AVSLUTTET, "Avsluttet")]

    mottatt = models.DateTimeField(auto_now_add=True, db_index=True)
    kilde = models.CharField(max_length=20, default="skjema")  # skjema | e-post
    navn = models.CharField(max_length=200, blank=True)
    epost = models.EmailField(blank=True)
    telefon = models.CharField(max_length=40, blank=True)
    type_arrangement = models.CharField(max_length=100, blank=True)
    antall = models.PositiveIntegerField(null=True, blank=True)
    dato_fra = models.DateField(null=True, blank=True)
    dato_til = models.DateField(null=True, blank=True)
    melding = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUSER, default=NY, db_index=True)
    svar = models.TextField("Svarutkast", blank=True)
    booking = models.ForeignKey(Booking, null=True, blank=True, on_delete=models.SET_NULL, related_name="henvendelser")
    besvart = models.DateTimeField(null=True, blank=True)
    raa = models.JSONField(default=dict, blank=True, editable=False)
    svar_token = models.CharField(max_length=16, blank=True, editable=False)

    class Meta:
        ordering = ["-mottatt"]
        verbose_name_plural = "henvendelser"

    def __str__(self):
        return f"{self.mottatt:%d.%m.%Y} {self.navn}"


class Melding(models.Model):
    """Én e-post i tråden til en henvendelse – sendt fra appen (ut) eller mottatt fra kunden (inn)."""
    UT, INN = "ut", "inn"
    henvendelse = models.ForeignKey(Henvendelse, on_delete=models.CASCADE, related_name="meldinger")
    retning = models.CharField(max_length=3, choices=[(UT, "Sendt"), (INN, "Mottatt")])
    tid = models.DateTimeField(auto_now_add=True, db_index=True)
    fra = models.CharField(max_length=254, blank=True)
    til = models.CharField(max_length=254, blank=True)
    emne = models.CharField(max_length=300, blank=True)
    tekst = models.TextField(blank=True)
    signatur = models.TextField(blank=True)
    vedlegg = models.JSONField(default=list, blank=True)  # [{"navn":..., "token":...}]
    message_id = models.CharField(max_length=300, blank=True, db_index=True)
    in_reply_to = models.CharField(max_length=300, blank=True)
    bruker = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    lest = models.BooleanField(default=False)

    class Meta:
        ordering = ["tid", "id"]
        verbose_name_plural = "meldinger"

    def __str__(self):
        return f"{self.get_retning_display()} {self.tid:%d.%m %H:%M} {self.emne}"
