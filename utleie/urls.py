from django.urls import path

from . import views

app_name = "utleie"
urlpatterns = [
    path("", views.app, name="app"),
    path("helse/", views.helse, name="helse"),
    path("ledig/", views.ledig, name="ledig"),
    path("api/aar/<int:aar>/", views.aar, name="aar"),
    path("api/hjem/", views.hjem, name="hjem"),
    path("api/okonomi/", views.okonomi, name="okonomi"),
    path("api/booking/<int:bid>/", views.booking, name="booking"),
    path("api/booking/lagre/", views.lagre, name="lagre"),
    path("api/booking/slett/", views.slett, name="slett"),
    path("api/booking/<int:bid>/husregler/", views.husregler_forhand, name="husregler_forhand"),
    path("api/husregler/send/", views.husregler_send, name="husregler_send"),
    path("booking/<int:bid>/husregler.eml", views.husregler_kladd, name="husregler_kladd"),
    path("api/importer/", views.importer_excel, name="importer"),
    path("api/sok/", views.sok, name="sok"),
    path("api/brreg/", views.brreg, name="brreg"),
    path("api/skjema/", views.skjema_inn, name="skjema_inn"),
    path("api/epost-inn/<str:hemmelig>/", views.epost_inn, name="epost_inn"),
    path("api/epost/status/", views.epost_status, name="epost_status"),
    path("api/epost/koble/", views.epost_koble, name="epost_koble"),
    path("api/epost/test/", views.epost_test, name="epost_test"),
    path("api/henvendelse/<int:hid>/traad/", views.traad_hent, name="traad_hent"),
    path("api/henvendelse/send/", views.traad_send, name="traad_send"),
    path("api/henvendelser/", views.henvendelser, name="henvendelser"),
    path("api/henvendelse/<int:hid>/", views.henvendelse, name="henvendelse"),
    path("api/henvendelse/lim-inn/", views.henvendelse_lim_inn, name="henvendelse_lim_inn"),
    path("api/henvendelse/oppdater/", views.henvendelse_oppdater, name="henvendelse_oppdater"),
    path("api/henvendelse/til-booking/", views.henvendelse_til_booking, name="henvendelse_til_booking"),
    path("api/tripletex/plan/<int:bid>/", views.tt_plan, name="tt_plan"),
    path("api/tripletex/fakturer/", views.tt_fakturer, name="tt_fakturer"),
    path("api/tripletex/betalinger/", views.tt_betalinger, name="tt_betalinger"),
]
