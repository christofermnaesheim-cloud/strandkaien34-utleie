"""Kjøres ved hver oppstart (start.sh). Lager første administrator fra ADMIN_BRUKER / ADMIN_EPOST / ADMIN_PASSORD
hvis det ikke finnes brukere ennå. Trygt å kjøre flere ganger."""
import os

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Førstegangsoppsett"

    def handle(self, *args, **opts):
        if User.objects.exists():
            return
        bruker, passord = os.environ.get("ADMIN_BRUKER"), os.environ.get("ADMIN_PASSORD")
        if not (bruker and passord):
            self.stdout.write("Ingen brukere ennå. Sett ADMIN_BRUKER og ADMIN_PASSORD i Railway og start på nytt.")
            return
        User.objects.create_superuser(bruker, os.environ.get("ADMIN_EPOST", ""), passord)
        self.stdout.write(f"Opprettet administrator «{bruker}». Sett opp to-trinns ved første innlogging.")
