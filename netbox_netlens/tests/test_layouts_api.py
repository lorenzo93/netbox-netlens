"""Layouts/preferences API tests (IMPLEMENTATION.md §10)."""
from django.contrib.auth import get_user_model
from django.test import TestCase

from netbox_netlens.models import SavedLayout
from netbox_netlens.tests.sample import build_sample_network


class LayoutsApiTest(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='viewer', password='pass')
        self.user.is_superuser = True
        self.user.save()
        build_sample_network()
        self.client.force_login(self.user)

    def test_put_merges_positions(self):
        resp = self.client.put('/api/plugins/netlens/layouts/physical/',
                               {'positions': {'device:1': [10, 20]}},
                               content_type='application/json')
        self.assertEqual(resp.status_code, 200)
        resp = self.client.put('/api/plugins/netlens/layouts/physical/',
                               {'positions': {'device:2': [30, 40]}},
                               content_type='application/json')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['positions'], {'device:1': [10, 20], 'device:2': [30, 40]})
        layout = SavedLayout.objects.get(user=self.user, view='physical')
        self.assertEqual(layout.positions, {'device:1': [10, 20], 'device:2': [30, 40]})

    def test_delete_clears(self):
        self.client.put('/api/plugins/netlens/layouts/logical/',
                        {'positions': {'device:1': [0, 0]}},
                        content_type='application/json')
        resp = self.client.delete('/api/plugins/netlens/layouts/logical/')
        self.assertEqual(resp.status_code, 204)
        self.assertFalse(SavedLayout.objects.filter(user=self.user, view='logical').exists())

    def test_invalid_view_400(self):
        resp = self.client.put('/api/plugins/netlens/layouts/bogus/',
                               {'positions': {}}, content_type='application/json')
        self.assertEqual(resp.status_code, 400)

    def test_invalid_positions_400(self):
        resp = self.client.put('/api/plugins/netlens/layouts/physical/',
                               {'positions': {'device:1': 'nope'}},
                               content_type='application/json')
        self.assertEqual(resp.status_code, 400)

    def test_preferences_roundtrip(self):
        resp = self.client.put('/api/plugins/netlens/preferences/',
                               {'options': {'show_vms': False, 'bogus_key': True},
                                'save_positions': True},
                               content_type='application/json')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['options'], {'show_vms': False})
        self.assertTrue(body['save_positions'])

    def test_saved_positions_override_layout(self):
        self.client.put('/api/plugins/netlens/layouts/physical/',
                        {'positions': {'device:1': [100, 200]}},
                        content_type='application/json')
        resp = self.client.get('/api/plugins/netlens/graph/', {'site': 'rome-dc'},
                               HTTP_ACCEPT='application/json')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('device:1', resp.json()['positions'])
