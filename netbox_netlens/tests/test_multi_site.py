"""Several sites in one drawing: VLANs and devices with the same name."""
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from netbox_netlens.graph.build import build_graph
from netbox_netlens.sample import build_campus_network, build_sample_network


class DuplicateVlanChipTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_sample_network()
        build_campus_network()

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = get_user_model().objects.create_user(username='viewer', password='pass', is_superuser=True)

    def chips(self, *sites):
        request = RequestFactory().get('/api/plugins/netlens/graph/', {'site': list(sites)})
        return build_graph(self.user, request.GET)['vlans']

    def test_same_vid_and_name_in_two_sites_get_the_site_name(self):
        chips = [(c['vid'], c['name'], c['qualifier'], c['key']) for c in self.chips('rome-dc', 'milan-campus')]
        self.assertEqual(chips, [
            (10, 'users', 'Milan Campus', 'vlan:10@milan-campus'),
            (10, 'users', 'Rome DC', 'vlan:10@rome-dc'),
            (20, 'servers', 'Milan Campus', 'vlan:20@milan-campus'),
            (20, 'servers', 'Rome DC', 'vlan:20@rome-dc'),
            (30, 'voice', 'Milan Campus', 'vlan:30@milan-campus'),
            (30, 'voice', 'Rome DC', 'vlan:30@rome-dc'),
            # One chip needs its site, so every chip shows it.
            (40, 'cameras', 'Milan Campus', 'vlan:40'),
            (50, 'wifi', 'Milan Campus', 'vlan:50'),
            # Same VID, different names: still two VLANs.
            (99, 'mgmt', 'Milan Campus', 'vlan:99@milan-campus'),
            (99, 'mgmt-orphan', 'Rome DC', 'vlan:99@rome-dc'),
        ])

    def test_single_site_keeps_plain_keys(self):
        chips = self.chips('rome-dc')
        self.assertEqual([c['key'] for c in chips], ['vlan:10', 'vlan:20', 'vlan:30', 'vlan:99'])
        self.assertTrue(all(c['qualifier'] is None for c in chips))


class DuplicateDeviceNameTest(TestCase):
    """Two sites with a device of the same name: both boxes name their site."""

    @classmethod
    def setUpTestData(cls):
        from dcim.models import Cable, Device, Interface
        build_sample_network()
        build_campus_network()
        rome_fw = Device.objects.get(name='fw-1')
        milan_fw = Device.objects.create(name='fw-1', site=Device.objects.get(name='milan-core-a').site,
                                         device_type=rome_fw.device_type, role=rome_fw.role)
        port = Interface.objects.create(device=Device.objects.get(name='milan-core-a'), name='Gi9/9',
                                        type='1000base-t')
        nic = Interface.objects.create(device=milan_fw, name='eth0', type='1000base-t')
        Cable.objects.create(a_terminations=[port], b_terminations=[nic])

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = get_user_model().objects.create_user(username='viewer', password='pass', is_superuser=True)

    def details(self, *sites):
        request = RequestFactory().get('/api/plugins/netlens/graph/', {'site': list(sites)})
        nodes = build_graph(self.user, request.GET)['nodes']
        return sorted((n['label'], n['detail']) for n in nodes if n['kind'] == 'device' and n['detail'])

    def test_only_the_shared_name_gets_the_site(self):
        self.assertEqual(self.details('rome-dc', 'milan-campus'), [('fw-1', 'Milan Campus'), ('fw-1', 'Rome DC')])

    def test_one_site_no_site_line(self):
        self.assertEqual(self.details('rome-dc'), [])
