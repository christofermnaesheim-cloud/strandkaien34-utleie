from django.contrib import admin
from django.contrib.auth import views as auth
from django.contrib.auth.views import LogoutView
from django.urls import include, path, reverse_lazy
from two_factor.admin import AdminSiteOTPRequired
from two_factor.urls import urlpatterns as tf_urls

# Adminpanelet krever innlogging med to-trinns bekreftelse.
admin.site.__class__ = AdminSiteOTPRequired
admin.site.site_header = "Strandkaien 34 – administrasjon"
admin.site.site_title = "Strandkaien 34"
admin.site.index_title = "Bookinger, brukere og logg"

urlpatterns = [
    path("", include(tf_urls)),
    path("logg-ut/", LogoutView.as_view(), name="logout"),
    path("passord/", auth.PasswordChangeView.as_view(template_name="registration/bytt.html", success_url=reverse_lazy("bytt_ferdig")), name="password_change"),
    path("passord/ferdig/", auth.PasswordChangeDoneView.as_view(template_name="registration/bytt_ferdig.html"), name="bytt_ferdig"),
    path("admin/", admin.site.urls),
    path("", include("utleie.urls")),
]
