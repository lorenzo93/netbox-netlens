"""Load the sample networks into the dev database (idempotent)."""
from django.core.management.base import BaseCommand

from netbox_netlens.sample import (
    add_campus_addresses, add_campus_dual_nic_host, add_campus_duplicate_name, add_campus_vms,
    add_sample_remote_access,
    add_sample_tunnels,
    build_campus_network,
    build_sample_network,
)


class Command(BaseCommand):
    help = 'Load the NetLens sample networks (Rome DC, and Milan Campus with --campus).'

    def add_arguments(self, parser):
        parser.add_argument('--campus', action='store_true',
                            help='Also load the larger Milan Campus network.')

    def handle(self, *args, **options):
        build_sample_network()
        if options['campus']:
            build_campus_network()
            add_campus_addresses()
            add_campus_dual_nic_host()
            add_campus_duplicate_name()
            add_campus_vms()
        add_sample_tunnels()
        if options['campus']:
            add_sample_remote_access()
        self.stdout.write(self.style.SUCCESS('Sample network(s) loaded (or already present).'))
