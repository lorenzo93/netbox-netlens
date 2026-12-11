"""Physical view builder tests (IMPLEMENTATION.md §13 M1)."""
from django.contrib.auth import get_user_model
from django.test import TestCase

from netbox_netlens.graph.build import build_graph
from netbox_netlens.tests.sample import build_sample_network


class PhysicalViewTest(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='viewer', password='pass')
        self.user.is_superuser = True
        self.user.save()
        build_sample_network()

    def get_graph(self, **params):
        from django.test import RequestFactory
        factory = RequestFactory()
        request = factory.get('/api/plugins/netlens/graph/', params)
        request.user = self.user
        return build_graph(self.user, request.GET)

    def test_nodes_and_lines_present(self):
        result = self.get_graph(site='rome-dc')
        self.assertIn('nodes', result)
        self.assertIn('lines', result)
        self.assertGreater(len(result['nodes']), 0)

    def test_lag_collapses_to_one_line(self):
        result = self.get_graph(site='rome-dc')
        lag_lines = [l for l in result['lines'] if l['kind'] == 'lag']
        self.assertEqual(len(lag_lines), 1)
        self.assertEqual(lag_lines[0]['label'], 'Po1')
        # No per-member cable lines between core-1 and acc-1 remain. (acc-2
        # also has a Te1/1, cabled to core-1 Te1/3: that line must stay.)
        ids = {n['label']: n['id'] for n in result['nodes']}
        pair = {ids['core-1'], ids['acc-1']}
        member_lines = [l for l in result['lines']
                        if l['kind'] == 'cable' and {l['source'], l['target']} == pair]
        self.assertEqual(len(member_lines), 0)
        self.assertEqual({lag_lines[0]['source'], lag_lines[0]['target']}, pair)

    def test_patch_panel_off_one_line(self):
        result = self.get_graph(site='rome-dc')
        # acc-2 <-> ap-1 through pp-1 front/rear: one line when patch panels are OFF
        acc2 = [n for n in result['nodes'] if n['label'] == 'acc-2'][0]
        ap1 = [n for n in result['nodes'] if n['label'] == 'ap-1'][0]
        lines = [l for l in result['lines']
                 if {l['source'], l['target']} == {f"device:{acc2['id'].split(':')[1]}",
                                                  f"device:{ap1['id'].split(':')[1]}"}]
        self.assertEqual(len(lines), 1)

    def test_lonely_absent_unless_show_unconnected(self):
        result = self.get_graph(site='rome-dc')
        labels = [n['label'] for n in result['nodes']]
        self.assertNotIn('lonely-1', labels)
        result2 = self.get_graph(site='rome-dc', show_unconnected='true')
        labels2 = [n['label'] for n in result2['nodes']]
        self.assertIn('lonely-1', labels2)

    def test_grouping_makes_group(self):
        result = self.get_graph(site='rome-dc')
        groups = result['groups']
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]['label'], '10 servers')

    def test_planned_excluded_by_default(self):
        result = self.get_graph(site='rome-dc')
        labels = [n['label'] for n in result['nodes']]
        self.assertNotIn('acc-3', labels)
        result2 = self.get_graph(site='rome-dc', show_planned='true')
        labels2 = [n['label'] for n in result2['nodes']]
        self.assertIn('acc-3', labels2)

    def test_empty_params_empty(self):
        result = self.get_graph()
        self.assertEqual(result, {'empty': True})

    def test_count_only(self):
        result = self.get_graph(site='rome-dc', count_only='1')
        self.assertIn('device_count', result)
        # 18 devices minus planned acc-3 (show_planned is off by default)
        self.assertEqual(result['device_count'], 17)
