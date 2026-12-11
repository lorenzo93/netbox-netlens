"""Consistency-check tests (IMPLEMENTATION.md §13 M1)."""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from netbox_netlens.graph.build import build_graph
from netbox_netlens.tests.sample import build_sample_network


class ChecksTest(TestCase):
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

    def findings_of(self, result):
        return {f['check'] for f in result['findings']}

    def test_vlan_mismatch_on_lag_and_trunk(self):
        result = self.get_graph(site='rome-dc')
        checks = self.findings_of(result)
        self.assertIn('vlan_mismatch', checks)
        # LAG between core-1 and acc-1: 30 missing on acc-1 side
        self.assertIn('native_vlan_mismatch', checks)

    def test_speed_and_mtu_mismatch_through_patch_panel(self):
        result = self.get_graph(site='rome-dc')
        checks = self.findings_of(result)
        self.assertIn('speed_mismatch', checks)
        self.assertIn('mtu_mismatch', checks)

    def test_disabled_interface(self):
        result = self.get_graph(site='rome-dc')
        checks = self.findings_of(result)
        self.assertIn('disabled_interface', checks)

    def test_ip_outside_prefix(self):
        result = self.get_graph(site='rome-dc')
        checks = self.findings_of(result)
        self.assertIn('ip_outside_prefix', checks)

    def test_duplicate_ip(self):
        result = self.get_graph(site='rome-dc')
        checks = self.findings_of(result)
        self.assertIn('duplicate_ip', checks)

    def test_vlan_without_prefix_and_orphan(self):
        result = self.get_graph(site='rome-dc')
        checks = self.findings_of(result)
        self.assertIn('vlan_without_prefix', checks)
        self.assertIn('orphan_vlan', checks)

    def test_unconnected_device(self):
        result = self.get_graph(site='rome-dc')
        checks = self.findings_of(result)
        self.assertIn('unconnected_device', checks)

    def test_planned_object(self):
        result = self.get_graph(site='rome-dc')
        checks = self.findings_of(result)
        self.assertIn('planned_object', checks)

    @override_settings(PLUGINS_CONFIG={'netbox_netlens': {'checks': ['vlan_mismatch']}})
    def test_checks_setting_disables_others(self):
        result = self.get_graph(site='rome-dc')
        checks = self.findings_of(result)
        self.assertIn('vlan_mismatch', checks)
        self.assertNotIn('speed_mismatch', checks)
        self.assertNotIn('duplicate_ip', checks)
