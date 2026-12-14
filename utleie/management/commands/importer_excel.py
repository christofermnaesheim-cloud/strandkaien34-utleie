"""python manage.py importer_excel Kalender_2027.xlsx [flere filer] – samme import som knappen i appen."""
from django.core.management.base import BaseCommand

from utleie.importer import importer


class Command(BaseCommand):
    help = "Importer gamle Excel-kalendere"

    def add_arguments(self, parser):
        parser.add_argument("filer", nargs="+")

    def handle(self, *args, **opts):
        for f in opts["filer"]:
            r = importer(f)
            self.stdout.write(f"{f}: {r['nye']} nye, {r['hoppet']} fantes fra før")
            for k in r["kontroller"]:
                self.stdout.write(f"  kontroller totalpris: {k}")
            for u in r["usikre"]:
                self.stdout.write(f"  uten farge (lagt inn som forespørsel): {u}")
