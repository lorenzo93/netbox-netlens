"""VPN tunnels on the physical view: lines, external endpoints, cards."""
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from vpn.models import IPSecProfile

from netbox_netlens.graph.build import build_graph
from netbox_netlens.sample import (
    add_campus_addresses, add_sample_tunnels, build_campus_network, build_sample_network,
)


class TunnelTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_sample_network()
        build_campus_network()
        add_campus_addresses()
        add_sample_tunnels()

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = get_user_model().objects.create_user(username='viewer', password='pass', is_superuser=True)

    def graph(self, **params):
        request = RequestFactory().get('/api/plugins/netlens/graph/', params)
        return build_graph(self.user, request.GET)

    def tunnel_lines(self, result):
        labels = {n['id']: n['label'] for n in result['nodes']}
        return sorted((labels[l['source']], labels[l['target']], f"{l['label']} / {l['protocol']}")
                      for l in result['lines'] if l['kind'] == 'tunnel')

    def test_site_to_site_far_end_is_an_external_box(self):
        result = self.graph(site='rome-dc')
        self.assertEqual(self.tunnel_lines(result), [
            ('core-1', 'fw-1', 'rome-mgmt-gre / GRE'),
            ('fw-1', 'milan-fw-1', 'rome-milan / IPsec'),
        ])
        ext = [n for n in result['nodes'] if n['kind'] == 'external']
        self.assertEqual([(n['label'], n['detail']) for n in ext], [('milan-fw-1', 'Milan Campus')])
        card = result['cards'][ext[0]['card']]
        self.assertIn({'label': 'Tunnels', 'value': 'rome-milan'}, card['fields'])

    def test_hub_and_spoke_draws_hub_to_each_spoke_only(self):
        result = self.graph(site='milan-campus')
        self.assertEqual(self.tunnel_lines(result), [
            ('milan-edge-rtr', 'milan-fw-1', 'milan-branches / WireGuard'),
            ('milan-edge-rtr', 'naples-rtr', 'milan-branches / WireGuard'),
            ('milan-edge-rtr', 'turin-rtr', 'milan-branches / WireGuard'),
            ('milan-fw-1', 'fw-1', 'rome-milan / IPsec'),
        ])
        # The drawn end is always the source, its tunnel interface the label.
        line = next(l for l in result['lines'] if (l['label'] or '').startswith('rome-milan'))
        self.assertEqual((line['source_label'], line['target_label']), ('Tunnel1', 'Tunnel1'))
        self.assertTrue(line['target'].startswith('ext:'))

    def test_tunnel_card_lists_every_endpoint_with_outside_ip(self):
        result = self.graph(site='milan-campus')
        line = next(l for l in result['lines'] if (l['label'] or '').startswith('milan-branches'))
        card = result['cards'][line['card']]
        self.assertEqual(card['title'], 'milan-branches')
        self.assertEqual(card['status'], 'Active')
        rows = card['sections'][0]['rows']
        self.assertEqual([(r[0], r[1]['text'], r[2]['text']) for r in rows], [
            ('Hub', 'milan-edge-rtr', 'wg0'), ('Spoke', 'milan-fw-1', 'wg0'),
            ('Spoke', 'naples-rtr', 'wg0'), ('Spoke', 'turin-rtr', 'wg0'),
        ])
        self.assertEqual(rows[0][3]['text'], '203.0.113.2/24')
        self.assertEqual(rows[1][3], '—')
        ipsec = result['cards'][next(l['card'] for l in result['lines'] if (l['label'] or '').startswith('rome-milan'))]
        profile = IPSecProfile.objects.get()
        self.assertIn({'label': 'IPsec profile', 'value': 'site-to-site', 'url': profile.get_absolute_url()},
                      ipsec['fields'])

    def test_tunnels_do_not_group_end_devices_or_count_as_cables(self):
        result = self.graph(site='milan-campus')
        for group in result['groups']:
            self.assertFalse(any(m.startswith('ext:') for m in group['members']))
        # milan-fw-1's tunnels are not cables: its unconnected status is unchanged
        # and no cable check runs on a tunnel.
        for line in result['lines']:
            if line['kind'] == 'tunnel':
                self.assertEqual((line['vlans'], line['warnings']), ([], []))

    def test_tunnel_hidden_from_users_who_cannot_see_it(self):
        from django.contrib.contenttypes.models import ContentType
        from users.models import ObjectPermission
        user = get_user_model().objects.create_user(username='limited', password='pass')
        perm = ObjectPermission.objects.create(name='view dcim+ipam', actions=['view'])
        perm.object_types.set(ContentType.objects.filter(app_label__in=['dcim', 'ipam']))
        perm.users.add(user)
        self.user = user
        result = self.graph(site='rome-dc')
        self.assertEqual([l for l in result['lines'] if l['kind'] == 'tunnel'], [])
        self.assertEqual([n for n in result['nodes'] if n['kind'] == 'external'], [])

    def test_sample_tunnels_are_idempotent(self):
        from vpn.models import Tunnel, TunnelTermination
        add_sample_tunnels()
        self.assertEqual(Tunnel.objects.count(), 3)
        self.assertEqual(TunnelTermination.objects.count(), 8)
