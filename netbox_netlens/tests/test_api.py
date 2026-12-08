from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from netbox_netlens.models import SavedLayout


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