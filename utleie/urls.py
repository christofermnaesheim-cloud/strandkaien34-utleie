from django.urls import path

from . import views

app_name = "utleie"
urlpatterns = [
    path("", views.app, name="app"),
    path("helse/", views.helse, name="helse"),
    path("api/aar/<int:aar>/", views.aar, name="aar"),
    path("api/booking/<int:bid>/", views.booking, name="booking"),
    path("api/booking/lagre/", views.lagre, name="lagre"),
    path("api/booking/slett/", views.slett, name="slett"),
    path("api/importer/", views.importer_excel, name="importer"),
    path("api/sok/", views.sok, name="sok"),
    path("api/brreg/", views.brreg, name="brreg"),
    path("api/tripletex/plan/<int:bid>/", views.tt_plan, name="tt_plan"),
    path("api/tripletex/fakturer/", views.tt_fakturer, name="tt_fakturer"),
    path("api/tripletex/betalinger/", views.tt_betalinger, name="tt_betalinger"),
]
