"""Virtual machines in the physical view: a node under each host, with a
"runs on" line, grouped per host above the group threshold."""
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from netbox_netlens.graph.build import build_graph
from netbox_netlens.sample import add_campus_vms, build_campus_network, build_sample_network


class PhysicalVmTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_sample_network()
        build_campus_network()
        add_campus_vms()

    def setUp(self):
        self.user = get_user_model().objects.create_user(username='vm-viewer', password='pass', is_superuser=True)

    def graph(self, **params):
        request = RequestFactory().get('/api/plugins/netlens/graph/', params)
        request.user = self.user
        return build_graph(self.user, request.GET)

    def device_id(self, result, label):
        return next(n['id'] for n in result['nodes'] if n['label'] == label and n['kind'] == 'device')

    def test_vms_hang_under_their_host(self):
        result = self.graph(site='milan-campus')
        vms = {n['label']: n for n in result['nodes'] if n['kind'] == 'vm'}
        self.assertEqual(len(vms), 13)
        srv1 = self.device_id(result, 'milan-srv-01')
        self.assertEqual(vms['milan-web-01']['host'], srv1)
        runs_on = [l for l in result['lines'] if l['kind'] == 'vm' and l['target'] == vms['milan-web-01']['id']]
        self.assertEqual([l['source'] for l in runs_on], [srv1])

    def test_vm_without_host_runs_on_first_cluster_host(self):
        result = self.graph(site='milan-campus')
        vm = next(n for n in result['nodes'] if n['label'] == 'milan-vm-unpinned')
        self.assertEqual(vm['host'], self.device_id(result, 'milan-srv-01'))

    def test_many_vms_on_one_host_are_grouped(self):
        result = self.graph(site='milan-campus')
        srv2 = self.device_id(result, 'milan-srv-02')
        group = next(g for g in result['groups'] if g.get('vms'))
        self.assertEqual(group['parent'], srv2)
        self.assertEqual(group['label'], '9 VMs')
        self.assertEqual(len(group['members']), 9)
        self.assertIn(group['id'], result['cards'])
        # the 3 VMs of srv-01 stay ungrouped
        self.assertEqual(len([g for g in result['groups'] if g.get('vms')]), 1)

    def test_runs_on_line_does_not_regroup_hosts(self):
        # The servers are still one "12 servers" group under their switch.
        result = self.graph(site='milan-campus')
        server_groups = [g for g in result['groups'] if not g.get('vms')]
        srv1 = self.device_id(result, 'milan-srv-01')
        self.assertTrue(any(srv1 in g['members'] for g in server_groups))

    def test_vm_card(self):
        result = self.graph(site='milan-campus')
        vm = next(n for n in result['nodes'] if n['label'] == 'milan-db-01')
        self.assertEqual(result['cards'][vm['card']]['title'], 'milan-db-01')

    def test_no_vms_when_option_off_or_host_out_of_scope(self):
        self.assertFalse([n for n in self.graph(site='milan-campus', show_vms='false')['nodes']
                          if n['kind'] == 'vm'])
        self.assertFalse([n for n in self.graph(site='rome-dc')['nodes'] if n['kind'] == 'vm'])
