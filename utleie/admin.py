from django.contrib import admin

from .models import Booking, Hendelse


class HendelseInline(admin.TabularInline):
    model = Hendelse
    extra = 0
    readonly_fields = ("tid", "bruker", "tekst")
    can_delete = False


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ("dato", "tittel", "type_arrangement", "pris", "status", "vask_status", "info_sendt", "kilde")
    list_filter = ("status", "vask_status", "kilde", "dato")
    search_fields = ("tittel", "kontaktperson", "epost", "telefon", "notat")
    date_hierarchy = "dato"
    readonly_fields = ("tripletex_kunde_id", "tripletex_ordre_id", "tripletex_faktura_id", "kilde")
    inlines = [HendelseInline]


from .models import Henvendelse  # noqa: E402


@admin.register(Henvendelse)
class HenvendelseAdmin(admin.ModelAdmin):
    list_display = ("mottatt", "navn", "type_arrangement", "antall", "dato_fra", "status", "kilde")
    list_filter = ("status", "kilde")
    search_fields = ("navn", "epost", "telefon", "melding")


from .models import Melding  # noqa: E402


@admin.register(Melding)
class MeldingAdmin(admin.ModelAdmin):
    list_display = ("tid", "retning", "fra", "til", "emne", "henvendelse")
    list_filter = ("retning",)
    search_fields = ("fra", "til", "emne", "tekst")
