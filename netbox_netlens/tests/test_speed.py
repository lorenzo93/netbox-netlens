from django.test import TestCase
from django.contrib.auth import get_user_model

from dcim.models import Device, DeviceRole, DeviceType, Interface, Manufacturer, Site

from netbox_netlens.graph.speed import parse_speed, width_for, lag_width, BUILTIN_WIDTHS


class ParseSpeedTest(TestCase):
    def setUp(self):
        self.role = DeviceRole.objects.create(name='Switch', slug='switch')
        self.mfr = Manufacturer.objects.create(name='M')
        self.dt = DeviceType.objects.create(manufacturer=self.mfr, model='T', slug='t')
        self.site = Site.objects.create(name='S', slug='s')
        self.dev = Device.objects.create(name='d1', device_type=self.dt, role=self.role, site=self.site)

    def mkif(self, name, type='1000base-t', speed=None):
        return Interface.objects.create(name=name, device=self.dev, type=type, speed=speed)

    def test_explicit_speed_wins(self):
        iface = self.mkif('eth0', type='10gbase-x-sfpp', speed=40000000)
        self.assertEqual(parse_speed(iface), 40000000)

    def test_parse_table(self):
        # The DB requires a type, so the None case is tested with a bare object.
        cases = {
            '1000base-t': 1000000,
            '10gbase-x-sfpp': 10000000,
            '2.5gbase-t': 2500000,
            '100gbase-x-qsfp28': 100000000,
            '40gbase-x-qsfpp': 40000000,
            'virtual': None,
            'other': None,
        }
        for idx, (type_slug, expected) in enumerate(cases.items()):
            iface = self.mkif(f'eth{idx}', type=type_slug)
            self.assertEqual(parse_speed(iface), expected, msg=type_slug)
        bare = Interface()
        bare.type = None
        self.assertIsNone(parse_speed(bare))

    def test_widths(self):
        self.assertEqual(width_for(1000000), 1.5)
        self.assertEqual(width_for(5000000), 2)
        self.assertEqual(width_for(10000000), 3)
        self.assertEqual(width_for(25000000), 4)
        self.assertEqual(width_for(50000000), 5)
        self.assertEqual(width_for(100000000), 6)
        self.assertEqual(width_for(None), 1.5)

    def test_custom_widths(self):
        custom = [(1000000, 1), (float('inf'), 9)]
        self.assertEqual(width_for(500000, custom), 1)
        self.assertEqual(width_for(100000000, custom), 9)

    def test_lag_width(self):
        # two 10G members -> sum 20G -> width 4 (<=25G) + 1 = 5
        self.assertEqual(lag_width([10000000, 10000000]), 5)
        # capped at 8
        self.assertLessEqual(lag_width([100000000] * 8), 8)