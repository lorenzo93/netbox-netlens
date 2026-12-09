"""Load the sample network into the dev database (idempotent: skips if `core-1` exists)."""
from django.core.management.base import BaseCommand

from netbox_netlens.tests.sample import build_sample_network


class Command(BaseCommand):
    help = 'Load the NetLens sample network (Rome DC) into the database.'

    def handle(self, *args, **options):
        build_sample_network()
        self.stdout.write(self.style.SUCCESS('Sample network loaded (or already present).'))