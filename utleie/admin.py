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
    inlines = [HendelseInline]
