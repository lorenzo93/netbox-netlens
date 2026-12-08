from django.test import TestCase
from django.contrib.auth import get_user_model

from dcim.models import Device, DeviceRole, DeviceType, Interface, Manufacturer, Site
from ipam.models import VLAN

from netbox_netlens.graph.vlans import allowed, carried, effective_interface


class AllowedTest(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='u', password='x')
        self.role = DeviceRole.objects.create(name='Switch', slug='switch')
        self.mfr = Manufacturer.objects.create(name='M')
        self.dt = DeviceType.objects.create(manufacturer=self.mfr, model='T', slug='t')
        self.site = Site.objects.create(name='S', slug='s')
        self.dev = Device.objects.create(name='d1', device_type=self.dt, role=self.role, site=self.site)
        self.v10 = VLAN.objects.create(vid=10, name='v10')
        self.v20 = VLAN.objects.create(vid=20, name='v20')
        self.v30 = VLAN.objects.create(vid=30, name='v30')

    def mkif(self, name, mode=None, untagged=None, tagged=None, lag=None):
        iface = Interface.objects.create(name=name, device=self.dev, mode=mode,
                                         untagged_vlan=untagged, lag=lag)
        if tagged:
            iface.tagged_vlans.set(tagged)
        return iface

    def test_no_mode_is_host_port(self):
        iface = self.mkif('eth0')
        vlans, has_mode = allowed(iface)
        self.assertFalse(has_mode)
        self.assertEqual(vlans, set())

    def test_access(self):
        iface = self.mkif('eth0', mode='access', untagged=self.v10)
        vlans, has_mode = allowed(iface)
        self.assertTrue(has_mode)
        self.assertEqual(vlans, {self.v10.pk})

    def test_tagged(self):
        iface = self.mkif('eth0', mode='tagged', untagged=self.v10, tagged=[self.v20, self.v30])
        vlans, has_mode = allowed(iface)
        self.assertEqual(vlans, {self.v10.pk, self.v20.pk, self.v30.pk})

    def test_tagged_all(self):
        iface = self.mkif('eth0', mode='tagged-all', untagged=self.v10)
        vlans, has_mode = allowed(iface)
        self.assertTrue(has_mode)
        self.assertEqual(vlans, 'ALL')

    def test_lag_member_inherits(self):
        lag = self.mkif('Po1', mode='tagged', tagged=[self.v10, self.v20])
        member = self.mkif('eth0', lag=lag)
        vlans, has_mode = allowed(member)
        self.assertEqual(vlans, {self.v10.pk, self.v20.pk})
        self.assertTrue(has_mode)

    def test_lag_member_with_own_mode_keeps_own(self):
        lag = self.mkif('Po1', mode='tagged', tagged=[self.v10])
        member = self.mkif('eth0', mode='access', untagged=self.v30, lag=lag)
        vlans, _ = allowed(member)
        self.assertEqual(vlans, {self.v30.pk})


class CarriedTest(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='u', password='x')
        self.role = DeviceRole.objects.create(name='Switch', slug='switch')
        self.mfr = Manufacturer.objects.create(name='M')
        self.dt = DeviceType.objects.create(manufacturer=self.mfr, model='T', slug='t')
        self.site = Site.objects.create(name='S', slug='s')
        self.d1 = Device.objects.create(name='d1', device_type=self.dt, role=self.role, site=self.site)
        self.d2 = Device.objects.create(name='d2', device_type=self.dt, role=self.role, site=self.site)
        self.v10 = VLAN.objects.create(vid=10, name='v10')
        self.v20 = VLAN.objects.create(vid=20, name='v20')
        self.v30 = VLAN.objects.create(vid=30, name='v30')

    def mkif(self, device, name, mode=None, untagged=None, tagged=None):
        iface = Interface.objects.create(name=name, device=device, mode=mode,
                                         untagged_vlan=untagged)
        if tagged:
            iface.tagged_vlans.set(tagged)
        return iface

    def test_both_tagged_intersect(self):
        a = self.mkif(self.d1, 'a', mode='tagged', tagged=[self.v10, self.v20, self.v30])
        b = self.mkif(self.d2, 'b', mode='tagged', tagged=[self.v10, self.v20])
        self.assertEqual(carried(a, b, {self.v10.pk, self.v20.pk, self.v30.pk}, {self.v10.pk, self.v20.pk}),
                         {self.v10.pk, self.v20.pk})

    def test_one_side_host_port_switch_decides(self):
        a = self.mkif(self.d1, 'a', mode='tagged', tagged=[self.v10, self.v20])
        b = self.mkif(self.d2, 'b')  # no mode
        result = carried(a, b, {self.v10.pk, self.v20.pk}, set())
        self.assertEqual(result, {self.v10.pk, self.v20.pk})

    def test_both_host_port_empty(self):
        a = self.mkif(self.d1, 'a')
        b = self.mkif(self.d2, 'b')
        self.assertEqual(carried(a, b, set(), set()), set())