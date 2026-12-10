"""Regression tests for the server-side bugs found in the code review.

Each test pins one bug so it cannot come back:

* both pills of a link showed the same interface name (target_label used the
  far end object even after the endpoints were swapped);
* the graph cache stored the user's saved positions, so a reset or a fresh
  save was ignored until the cache expired;
* the LAG collapse swallowed plain parallel cables between the same devices;
* cards had no VLANs/peers (hard-coded "—"), link cards were empty, and
  warnings were raw check ids;
* the "IP outside prefix" finding printed the VLAN's database id;
* count_only built the whole graph just to count devices;
* every cable path cost several queries (N+1 through connected_endpoints).
"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext

from netbox_netlens.graph.build import build_graph
from netbox_netlens.models import SavedLayout
from netbox_netlens.tests.sample import build_campus_network, build_sample_network


class _GraphTestCase(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = get_user_model().objects.create_user(username='viewer', password='pass')
        self.user.is_superuser = True
        self.user.save()
        build_sample_network()

    def get_graph(self, **params):
        request = RequestFactory().get('/api/plugins/netlens/graph/', params)
        return build_graph(self.user, request.GET)

    def node_id(self, result, label):
        return next(n['id'] for n in result['nodes'] if n['label'] == label)

    def lines_between(self, result, a, b):
        ids = {self.node_id(result, a), self.node_id(result, b)}
        return [l for l in result['lines'] if {l['source'], l['target']} == ids]


class LineLabelsTest(_GraphTestCase):
    def test_each_end_has_its_own_interface_name(self):
        result = self.get_graph(site='rome-dc')
        (line,) = self.lines_between(result, 'core-1', 'acc-2')
        labels = {line['source']: line['source_label'], line['target']: line['target_label']}
        self.assertEqual(labels[self.node_id(result, 'core-1')], 'Te1/3')
        self.assertEqual(labels[self.node_id(result, 'acc-2')], 'Te1/1')

    def test_disabled_link_labels(self):
        result = self.get_graph(site='rome-dc')
        (line,) = self.lines_between(result, 'acc-1', 'fw-1')
        labels = {line['source']: line['source_label'], line['target']: line['target_label']}
        self.assertEqual(labels[self.node_id(result, 'acc-1')], 'Gi1/0/48')
        self.assertEqual(labels[self.node_id(result, 'fw-1')], 'eth1')


class PositionsNotCachedTest(_GraphTestCase):
    def test_saved_positions_are_fresh_on_every_load(self):
        first = self.get_graph(site='rome-dc')
        self.assertEqual(first['positions'], {})
        # .update() fires no signal, so the graph cache is NOT invalidated:
        # the positions must still be read fresh.
        layout = SavedLayout.objects.create(user=self.user, view='physical', positions={})
        SavedLayout.objects.filter(pk=layout.pk).update(positions={'device:1': [1, 2]})
        second = self.get_graph(site='rome-dc')
        self.assertEqual(second['positions'], {'device:1': [1, 2]})
        SavedLayout.objects.filter(pk=layout.pk).update(positions={})
        third = self.get_graph(site='rome-dc')
        self.assertEqual(third['positions'], {})


class CacheInvalidationTest(_GraphTestCase):
    def test_tagged_vlan_change_refreshes_the_graph(self):
        from dcim.models import Interface
        from ipam.models import VLAN
        result = self.get_graph(site='rome-dc')
        (line,) = self.lines_between(result, 'core-1', 'acc-2')
        self.assertIn('vlan_mismatch', line['warnings'])
        # Add VLAN 99 on core-1 Te1/3: only an m2m change, no post_save.
        iface = Interface.objects.get(device__name='core-1', name='Te1/3')
        iface.tagged_vlans.add(VLAN.objects.get(vid=99))
        result = self.get_graph(site='rome-dc')
        (line,) = self.lines_between(result, 'core-1', 'acc-2')
        self.assertNotIn('vlan_mismatch', line['warnings'])

    def test_saving_a_layout_keeps_the_graph_cache(self):
        from django.core.cache import cache
        self.get_graph(site='rome-dc')
        gen = cache.get('netlens:gen')
        SavedLayout.objects.create(user=self.user, view='physical', positions={'device:1': [0, 0]})
        self.assertEqual(cache.get('netlens:gen'), gen)


class DualNicHostTest(_GraphTestCase):
    """milan-nas-01: an IP on each of two NICs, cabled to access ports
    untagged in VLAN 10 and VLAN 20; the NICs themselves have no VLAN mode."""

    def setUp(self):
        super().setUp()
        build_campus_network()

    def test_each_link_carries_its_access_vlan(self):
        result = self.get_graph(site='milan-campus')
        vid = {v['id']: v['vid'] for v in result['vlans']}
        (to_acc02,) = self.lines_between(result, 'milan-nas-01', 'milan-bldg1-acc-02')
        (to_acc03,) = self.lines_between(result, 'milan-nas-01', 'milan-bldg2-acc-03')
        self.assertEqual([vid[v] for v in to_acc02['vlans']], [10])
        self.assertEqual([vid[v] for v in to_acc03['vlans']], [20])
        self.assertNotIn('vlan_mismatch', to_acc02['warnings'] + to_acc03['warnings'])

    def test_ips(self):
        result = self.get_graph(site='milan-campus')
        nas = next(n for n in result['nodes'] if n['label'] == 'milan-nas-01')
        self.assertEqual(nas['primary_ip'], '')
        self.assertEqual(nas['ip'], '172.16.10.5/24')   # eth0 before eth1
        self.assertEqual(nas['ip_count'], 2)
        # each IP belongs to the access VLAN of the switch port it is cabled to
        self.assertEqual(nas['ip_by_vlan'], {'vlan:10': '172.16.10.5/24', 'vlan:20': '172.16.20.5/24'})
        card = result['cards'][nas['card']]
        ip_rows = next(sec['rows'] for sec in card['sections'] if sec['title'] == 'IP addresses')
        self.assertEqual([(r[0], r[1]['text']) for r in ip_rows],
                         [('eth0', '172.16.10.5/24'), ('eth1', '172.16.20.5/24')])


class ScopeTest(_GraphTestCase):
    def labels(self, result):
        return {n['label'] for n in result['nodes']}

    def test_searching_one_device_still_draws_it(self):
        # Its peers are out of scope, so no line is drawn, but it is cabled:
        # hiding it as "unconnected" left an empty drawing.
        result = self.get_graph(q='core-1', show_unconnected='0')
        self.assertEqual(self.labels(result), {'core-1'})

    def test_really_unconnected_devices_stay_hidden(self):
        result = self.get_graph(site='rome-dc', show_unconnected='0')
        self.assertNotIn('lonely-1', self.labels(result))

    def test_neighbors_are_one_cable_hop_away(self):
        result = self.get_graph(q='core-1', show_neighbors='1')
        labels = self.labels(result)
        self.assertTrue({'core-1', 'acc-1', 'acc-2'} <= labels, labels)
        # fw-1 hangs off acc-1 and ap-1 off acc-2: two hops from core-1.
        self.assertNotIn('fw-1', labels)
        self.assertNotIn('ap-1', labels)

    def test_ip_falls_back_to_an_interface_address(self):
        from dcim.models import Device, Interface
        from ipam.models import IPAddress
        dev = Device.objects.get(name='acc-1')
        dev.primary_ip4 = None
        dev.save()
        iface = Interface.objects.filter(device=dev).order_by('name').first()
        IPAddress.objects.create(address='10.1.2.3/24', assigned_object=iface)
        node = next(n for n in self.get_graph(site='rome-dc')['nodes'] if n['label'] == 'acc-1')
        self.assertEqual(node['primary_ip'], '')
        self.assertTrue(node['ip'], 'no fallback IP for a device without a primary IP')

    def test_device_with_several_ips(self):
        # srv-1: 10.0.20.11 and 10.0.20.200 (VLAN 20 servers) + 192.168.255.9.
        result = self.get_graph(site='rome-dc', show_end_devices='1')
        group_members = {m for g in result['groups'] for m in g['members']}
        srv = next(n for n in result['nodes'] if n['label'] == 'srv-1')
        self.assertIn(srv['id'], group_members)
        self.assertEqual(srv['ip_count'], 3)
        self.assertTrue(srv['ip_by_vlan'].get('vlan:20', '').startswith('10.0.20.'), srv['ip_by_vlan'])

    def test_untagged_vs_tagged_vlans_on_links(self):
        result = self.get_graph(site='rome-dc')
        vid = {v['id']: v['vid'] for v in result['vlans']}

        def untagged(a, b):
            (line,) = self.lines_between(result, a, b)
            return sorted(vid[v] for v in line['untagged_vlans'])
        self.assertEqual(untagged('acc-1', 'srv-1'), [20])     # access port -> host NIC
        self.assertEqual(untagged('core-1', 'acc-1'), [])      # LAG trunk: all tagged
        # native 10 on core-1 but 20 on acc-2: untagged on one end only -> tagged
        self.assertEqual(untagged('core-1', 'acc-2'), [])

    def test_end_devices_can_be_hidden(self):
        # drop_end_devices() existed but was never called: the option did nothing.
        labels = self.labels(self.get_graph(site='rome-dc', show_end_devices='0'))
        self.assertIn('core-1', labels)
        self.assertNotIn('ap-1', labels)
        self.assertFalse([l for l in labels if l.startswith('srv-')], labels)

    def test_vlan_findings_only_cover_vlans_in_scope(self):
        from ipam.models import VLAN
        VLAN.objects.create(vid=777, name='elsewhere')
        result = self.get_graph(site='rome-dc')
        messages = [f['message'] for f in result['findings']]
        self.assertFalse([m for m in messages if 'VLAN 777' in m], messages)
        self.assertEqual(len(messages), len(set(messages)), 'duplicate findings')


class CountOnlyTest(_GraphTestCase):
    def test_count_only_does_not_build_the_graph(self):
        with mock.patch('netbox_netlens.graph.build.load') as load:
            result = self.get_graph(site='rome-dc', count_only='1')
        load.assert_not_called()
        self.assertEqual(result['device_count'], 17)  # 18 minus planned acc-3

    def test_count_respects_options(self):
        result = self.get_graph(site='rome-dc', count_only='1', show_planned='1')
        self.assertEqual(result['device_count'], 18)


class CardsTest(_GraphTestCase):
    def test_device_card_lists_connected_interfaces_with_vlans_and_peers(self):
        result = self.get_graph(site='rome-dc')
        card = result['cards'][self.node_id(result, 'core-1')]
        section = card['sections'][0]
        rows = {r[0]['text']: r for r in section['rows']}
        self.assertEqual(rows['Te1/3'][2], '10, 20')
        self.assertEqual(rows['Te1/3'][3], 'acc-2 Te1/1')
        self.assertEqual(rows['Te1/1'][3], 'acc-1 Te1/1')
        # Unconnected interfaces (mgmt0) are not listed as connected.
        self.assertNotIn('mgmt0', rows)
        self.assertTrue(section['title'].startswith('Interfaces ('))
        # IP addresses section
        ip_section = next(s for s in card['sections'] if s['title'] == 'IP addresses')
        self.assertIn('192.168.255.1/24', [r[1]['text'] for r in ip_section['rows']])
        self.assertEqual(card['status'], 'Active')

    def test_cable_card_describes_both_sides_and_the_mismatch(self):
        result = self.get_graph(site='rome-dc')
        (line,) = self.lines_between(result, 'core-1', 'acc-2')
        card = result['cards'][line['card']]
        fields = {f['label']: f for f in card['fields']}
        self.assertIn('core-1 Te1/3', [fields['A side']['value'], fields['B side']['value']])
        self.assertIn('acc-2 Te1/1', [fields['A side']['value'], fields['B side']['value']])
        modes = {fields['A mode']['value'], fields['B mode']['value']}
        self.assertIn('Tagged · 10, 20 (native 10)', modes)
        self.assertIn('Tagged · 10, 20, 99 (native 20)', modes)
        self.assertEqual(fields['Carries']['vlans'], line['vlans'])
        warnings = {w['check']: w['message'] for w in card['warnings']}
        self.assertIn('VLAN 99 only on acc-2 Te1/1', warnings['vlan_mismatch'])
        self.assertIn('Native VLAN 10 on core-1 Te1/3 vs 20 on acc-2 Te1/1',
                      warnings['native_vlan_mismatch'])

    def test_cable_card_terminations_are_not_duplicated(self):
        from dcim.models import Cable
        from netbox_netlens.graph.cards import cable_card
        cable = Cable.objects.first()
        rows = cable_card(cable)['sections'][0]['rows']
        for end, obj in rows:
            self.assertIn(end, ('A', 'B'))
            self.assertNotEqual(end, obj['text'])

    def test_lag_card_names_the_lag_and_its_members(self):
        result = self.get_graph(site='rome-dc')
        lag = next(l for l in result['lines'] if l['kind'] == 'lag')
        card = result['cards'][lag['card']]
        fields = {f['label']: f['value'] for f in card['fields']}
        self.assertIn('Te1/1↔Te1/1', fields['Members'])
        self.assertEqual(lag['members'], 2)
        warnings = {w['check']: w['message'] for w in card['warnings']}
        self.assertIn('VLAN 30 only on core-1 Po1', warnings['vlan_mismatch'])

    def test_path_card_through_patch_panel(self):
        result = self.get_graph(site='rome-dc')
        (line,) = self.lines_between(result, 'acc-2', 'ap-1')
        card = result['cards'][line['card']]
        self.assertEqual(card['sections'][0]['title'], 'Cables')
        self.assertEqual(len(card['sections'][0]['rows']), 2)
        warnings = {w['check']: w['message'] for w in card['warnings']}
        self.assertIn('MTU 1500', warnings['mtu_mismatch'])
        self.assertIn('1G', warnings['speed_mismatch'])
        self.assertIn('100M', warnings['speed_mismatch'])

    def test_group_has_a_card(self):
        result = self.get_graph(site='rome-dc')
        group = result['groups'][0]
        card = result['cards'][group['id']]
        self.assertEqual(len(card['sections'][0]['rows']), 10)

    def test_findings_use_detailed_messages(self):
        result = self.get_graph(site='rome-dc')
        messages = [f['message'] for f in result['findings']]
        self.assertIn('Native VLAN 10 on core-1 Te1/3 vs 20 on acc-2 Te1/1.', messages)
        outside = next(f['message'] for f in result['findings'] if f['check'] == 'ip_outside_prefix')
        # VID, not the VLAN's database id
        self.assertIn('VLAN 10', outside)
        self.assertIn('acc-2 Gi1/0/5', outside)


class CampusTest(_GraphTestCase):
    def setUp(self):
        super().setUp()
        build_campus_network()

    def test_parallel_non_lag_cables_stay_separate(self):
        result = self.get_graph(site='milan-campus')
        lines = self.lines_between(result, 'milan-dist-1', 'milan-dist-2')
        self.assertEqual(len(lines), 2)
        self.assertEqual({l['kind'] for l in lines}, {'cable'})

    def test_core_lag_collapses_and_sums_member_speeds(self):
        result = self.get_graph(site='milan-campus')
        (lag,) = self.lines_between(result, 'milan-core-a', 'milan-core-b')
        self.assertEqual(lag['kind'], 'lag')
        self.assertEqual(lag['speed_kbps'], 200000000)
        self.assertEqual(lag['source_label'], 'Po10')

    def test_vlan_mismatch_on_one_uplink(self):
        result = self.get_graph(site='milan-campus')
        lines = self.lines_between(result, 'milan-dist-2', 'milan-bldg2-acc-04')
        self.assertEqual(lines[0]['warnings'], ['vlan_mismatch'])
        card = result['cards'][lines[0]['card']]
        self.assertIn('VLAN 40 only on milan-dist-2', card['warnings'][0]['message'])

    def test_query_count_is_bounded(self):
        # Far ends are resolved from the preloaded paths: the number of
        # queries must not grow with the number of cables (was 450+).
        from django.core.cache import cache
        cache.clear()
        with CaptureQueriesContext(connection) as ctx:
            self.get_graph(site='milan-campus')
        self.assertLess(len(ctx.captured_queries), 80)
