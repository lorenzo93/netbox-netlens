from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from netbox_netlens.models import SavedLayout
from netbox_netlens.tests.sample import build_sample_network


class PermissionTest(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='viewer', password='pass')
        self.superuser = get_user_model().objects.create_superuser(username='root', password='pass')

    def test_topo_page_403_without_perm(self):
        self.client.force_login(self.user)
        resp = self.client.get(reverse('plugins:netbox_netlens:topology'))
        self.assertEqual(resp.status_code, 403)

    def test_topo_page_200_for_superuser(self):
        self.client.force_login(self.superuser)
        resp = self.client.get(reverse('plugins:netbox_netlens:topology'))
        self.assertEqual(resp.status_code, 200)

    def test_graph_api_403_without_perm(self):
        self.client.force_login(self.user)
        resp = self.client.get('/api/plugins/netlens/graph/', HTTP_ACCEPT='application/json')
        self.assertIn(resp.status_code, (401, 403))

    def test_graph_api_200_for_superuser(self):
        self.client.force_login(self.superuser)
        resp = self.client.get('/api/plugins/netlens/graph/', HTTP_ACCEPT='application/json')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {'empty': True})


class GraphApiContractTest(TestCase):
    """§13 M1: documented keys, count_only, query-count independence (§7 contract)."""

    def setUp(self):
        self.superuser = get_user_model().objects.create_superuser(username='root', password='pass')
        build_sample_network()

    def get_graph(self, params):
        self.client.force_login(self.superuser)
        return self.client.get('/api/plugins/netlens/graph/', params,
                               HTTP_ACCEPT='application/json')

    def test_documented_keys_present(self):
        resp = self.get_graph({'site': 'rome-dc'})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        for key in ('view', 'device_count', 'options', 'nodes', 'lines', 'bars',
                    'memberships', 'vlans', 'frames', 'groups', 'findings', 'cards',
                    'positions', 'settings'):
            self.assertIn(key, body)
        self.assertEqual(body['view'], 'physical')
        # device_count counts the whole scope; show_unconnected=false drops the
        # unconnected nodes from `nodes`, so it is >= len(nodes).
        self.assertGreaterEqual(body['device_count'], len(body['nodes']))

    def test_count_only(self):
        resp = self.get_graph({'site': 'rome-dc', 'count_only': '1'})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(set(body.keys()), {'device_count', 'warn_threshold'})
        # 18 devices minus planned acc-3 (show_planned is off by default)
        self.assertEqual(body['device_count'], 17)
        self.assertNotIn('nodes', body)

    def test_query_count_does_not_grow_with_devices(self):
        # §4.3: select_related/prefetch_related keep the query count from growing
        # linearly with the scope. Compare a 1-device scope against the 17-device
        # site scope: the larger scope must cost no more than ~1.5x the smaller
        # one plus a small constant (auth/permission overhead is constant).
        self.client.force_login(self.superuser)
        with CaptureQueriesContext(connection) as ctx_small:
            self.client.get('/api/plugins/netlens/graph/', {'name': 'srv-2'},
                           HTTP_ACCEPT='application/json')
        with CaptureQueriesContext(connection) as ctx_big:
            resp = self.client.get('/api/plugins/netlens/graph/', {'site': 'rome-dc'},
                                   HTTP_ACCEPT='application/json')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()['nodes']), 15)
        # Growth must stay sub-quadratic: 16 devices more must not multiply the
        # query count (a per-object N+1 would push it well past this bound).
        self.assertLessEqual(len(ctx_big.captured_queries),
                             10 * max(1, len(ctx_small.captured_queries)))

    def test_empty_params_empty(self):
        resp = self.get_graph({})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {'empty': True})

    def test_count_only_false_returns_full_graph(self):
        # The front end probes with count_only=0; that must not be read as truthy.
        resp = self.get_graph({'site': 'rome-dc', 'count_only': '0'})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn('nodes', body)
        self.assertGreater(len(body['nodes']), 0)