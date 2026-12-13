"""Shared tail of the view builders: sorting, cards, findings (§7/§7.1)."""
from django.utils.translation import gettext as _

from netbox_netlens.graph.checks import duplicate_ips


def finalize(data, nodes, lines, bars, memberships, vlans, frames, groups,
             extra_cards=None, line_messages=None):
    """Sort all §7 lists, attach cards, compute findings. Mutates and returns the result dict.

    `extra_cards` are prebuilt cards (links, groups) keyed by card id;
    `line_messages` maps line id -> {check id: plain-language message}.
    """
    nodes.sort(key=lambda n: n['id'])
    lines.sort(key=lambda l: l['id'])
    bars.sort(key=lambda b: b['id'])
    memberships.sort(key=lambda m: m['id'])
    # By VID (not by the 'vlan:<pk>' string, where 'vlan:10' < 'vlan:9'), so
    # the same VID of two sites sits side by side.
    vlans.sort(key=lambda v: (v.get('vid') or 0, v.get('name') or '', v.get('qualifier') or '', v['id']))
    frames.sort(key=lambda f: f['id'])
    groups.sort(key=lambda g: g['id'])

    enabled = _checks_enabled()
    findings = _findings(data, nodes, lines, enabled, line_messages or {})
    findings.sort(key=lambda f: (f['check'], f['message']))

    cards = _cards(data, nodes, findings)
    for card_id, card in (extra_cards or {}).items():
        cards.setdefault(card_id, card)
    _line_cards(data, lines, cards)

    return {
        'view': data.view,
        'device_count': len(data.devices),
        'options': data.options,
        'nodes': nodes,
        'lines': lines,
        'bars': bars,
        'memberships': memberships,
        'vlans': vlans,
        'frames': frames,
        'groups': groups,
        'findings': findings,
        'cards': cards,
    }


def _checks_enabled():
    from netbox_netlens.graph.options import checks_enabled
    return checks_enabled()


CABLE_CHECK_IDS = {'vlan_mismatch', 'native_vlan_mismatch', 'speed_mismatch',
                   'mtu_mismatch', 'disabled_interface'}


def _node_vlan_sets(data, ifaces=None):
    """node_id -> set of VLAN pks the node carries (same rules as the logical view)."""
    from collections import defaultdict
    from netbox_netlens.graph.vlans import effective_interface
    sets = defaultdict(set)
    if ifaces is None:
        ifaces = list(data.interfaces) + list(getattr(data, 'vm_interfaces', None) or [])
    for iface in ifaces:
        nid = None
        if getattr(iface, 'device_id', None):
            nid = f'device:{iface.device_id}'
        elif getattr(iface, 'virtual_machine_id', None):
            nid = f'vm:{iface.virtual_machine_id}'
        if nid is None:
            continue
        eff = effective_interface(iface)
        mode = eff.mode
        if mode == 'access' and eff.untagged_vlan_id:
            sets[nid].add(eff.untagged_vlan_id)
        elif mode == 'tagged':
            if eff.untagged_vlan_id:
                sets[nid].add(eff.untagged_vlan_id)
            for v in eff.tagged_vlans.all():
                sets[nid].add(v.pk)
        elif mode == 'q-in-q' and eff.qinq_svlan_id:
            sets[nid].add(eff.qinq_svlan_id)
    return sets


def _cable_check_message(check_id, line):
    src = line.get('source_label') or line.get('source')
    tgt = line.get('target_label') or line.get('target')
    texts = {
        'vlan_mismatch': _('VLAN sets differ between %(src)s and %(tgt)s.') % {'src': src, 'tgt': tgt},
        'native_vlan_mismatch': _('Native VLAN differs between %(src)s and %(tgt)s.') % {'src': src, 'tgt': tgt},
        'speed_mismatch': _('Speed differs between %(src)s and %(tgt)s.') % {'src': src, 'tgt': tgt},
        'mtu_mismatch': _('MTU differs between %(src)s and %(tgt)s.') % {'src': src, 'tgt': tgt},
        'disabled_interface': _('Interface %(src)s or %(tgt)s is disabled.') % {'src': src, 'tgt': tgt},
    }
    return texts.get(check_id, '')


def _findings(data, nodes, lines, enabled, line_messages=None):
    from netbox_netlens.graph.checks import orphan_vlans

    findings = []
    if enabled is None or 'unconnected_device' in enabled:
        # §8.1 step 10: unconnected = a device in scope with no line.
        # Compute from the loaded interfaces (each has a cable path when cabled),
        # not from the nodes: nodes with show_unconnected=false have them dropped.
        connected_device_ids = set()
        for iface in data.interfaces:
            dev_id = getattr(iface, 'device_id', None)
            if dev_id is None:
                continue
            if data.endpoints.get(iface.pk):
                connected_device_ids.add(dev_id)
        for dev in data.devices:
            if dev.pk not in connected_device_ids:
                findings.append({
                    'check': 'unconnected_device',
                    'message': _('Device %(name)s has no cable.') % {'name': dev.name},
                    'objects': [f'device:{dev.pk}'],
                })
    if enabled is None or 'planned_object' in enabled:
        from dcim.choices import DeviceStatusChoices, LinkStatusChoices
        for dev in data.devices:
            if dev.status == DeviceStatusChoices.STATUS_PLANNED:
                findings.append({
                    'check': 'planned_object',
                    'message': _('Object %(name)s is planned.') % {'name': dev.name},
                    'objects': [f'device:{dev.pk}'],
                })
        for cable in data.cables:
            if cable.status == LinkStatusChoices.STATUS_PLANNED:
                findings.append({
                    'check': 'planned_object',
                    'message': _('Cable %(id)d is planned.') % {'id': cable.pk},
                    'objects': [f'cable:{cable.pk}'],
                })
    if enabled is None or 'duplicate_ip' in enabled:
        for addr, vrf_id, objs in duplicate_ips(data.ip_addresses):
            dev_ids = sorted({
                f'device:{o.assigned_object.device_id}' for o in objs
                if getattr(o, 'assigned_object', None) and getattr(o.assigned_object, 'device_id', None)
            })
            findings.append({
                'check': 'duplicate_ip',
                'message': _('IP %(addr)s is assigned to more than one interface.') % {'addr': addr},
                'objects': dev_ids,
            })
    if enabled is None or 'vlan_without_prefix' in enabled:
        prefix_vlan_ids = {p.vlan_id for p in data.prefixes if p.vlan_id}
        # Only VLANs the drawn devices use: data.vlans is every VLAN the user
        # can see, so other sites' VLANs were reported here too.
        used_vlan_ids = set().union(*_node_vlan_sets(data).values())
        vlan_by_pk = {v.pk: v for v in data.vlans}
        for vid in sorted(used_vlan_ids - prefix_vlan_ids):
            vlan = vlan_by_pk.get(vid)
            if vlan is None:
                continue
            findings.append({
                'check': 'vlan_without_prefix',
                'message': _('VLAN %(vid)d (%(name)s) has no prefix.') % {'vid': vlan.vid, 'name': vlan.name},
                'objects': [f'vlan:{vid}'],
            })
    if enabled is None or 'orphan_vlan' in enabled:
        node_vlan_sets = _node_vlan_sets(data)
        orphan = orphan_vlans(node_vlan_sets)
        for vid in sorted(orphan):
            vlan = next((v for v in data.vlans if v.pk == vid), None)
            if vlan is None:
                continue
            findings.append({
                'check': 'orphan_vlan',
                'message': _('VLAN %(vid)d (%(name)s) is carried by only one node.') % {
                    'vid': vlan.vid, 'name': vlan.name},
                'objects': [f'vlan:{vid}'],
            })
    # --- cable checks (§8.3 first five): aggregate from line warnings -----------
    for line in lines:
        for check_id in line.get('warnings', []):
            if (check_id in CABLE_CHECK_IDS
                    and (enabled is None or check_id in enabled)):
                detail = (line_messages or {}).get(line['id'], {}).get(check_id)
                findings.append({
                    'check': check_id,
                    'message': detail or _cable_check_message(check_id, line),
                    'objects': [line['id']],
                })
    if enabled is None or 'ip_outside_prefix' in enabled:
        from netbox_netlens.graph.checks import ips_outside_prefix
        vlan_prefix_map = {}
        for prefix in data.prefixes:
            if prefix.vlan_id:
                vlan_prefix_map.setdefault(prefix.vlan_id, []).append(prefix)
        for iface in data.interfaces:
            for _if, _ip in ips_outside_prefix([iface], vlan_prefix_map):
                dev_id = getattr(_if, 'device_id', None)
                if dev_id is None:
                    continue
                findings.append({
                    'check': 'ip_outside_prefix',
                    'message': _('IP %(ip)s on %(iface)s is outside the prefixes of VLAN %(vid)d.') % {
                        'ip': _ip.address, 'iface': f'{_if.device.name} {_if.name}',
                        'vid': _if.untagged_vlan.vid if _if.untagged_vlan else _if.untagged_vlan_id,
                    },
                    'objects': [f'device:{dev_id}'],
                })
    return findings


def _cards(data, nodes, findings):
    from django.contrib.contenttypes.models import ContentType
    from dcim.models import Interface
    iface_ct_id = ContentType.objects.get_for_model(Interface).pk
    ifaces_by_dev = {}
    for iface in data.interfaces:
        dev_id = getattr(iface, 'device_id', None)
        if dev_id is not None:
            ifaces_by_dev.setdefault(dev_id, []).append(iface)
    cards = {}
    for node in nodes:
        if node['kind'] == 'device':
            dev = next((d for d in data.devices if f'device:{d.pk}' == node['id']), None)
            if dev is None:
                continue
            ifaces = ifaces_by_dev.get(dev.pk, [])
            iface_pks = {i.pk for i in ifaces}
            ips = [ip for ip in data.ip_addresses
                   if ip.assigned_object_type_id == iface_ct_id and ip.assigned_object_id in iface_pks]
            warnings = [f for f in findings if f'device:{dev.pk}' in f['objects']]
            cards[node['id']] = _device_card(dev, ifaces, warnings, ips, data.endpoints)
        elif node['kind'] == 'vm':
            vm = next((v for v in data.vms if f'vm:{v.pk}' == node['id']), None)
            if vm is not None:
                warnings = [f for f in findings if f'vm:{vm.pk}' in f['objects']]
                cards[node['id']] = _vm_card(vm, warnings)
    return cards


def _device_card(dev, ifaces, warnings, ips=None, endpoints=None):
    from netbox_netlens.graph.cards import device_card
    card = device_card(dev, interfaces=ifaces, ip_addresses=ips, endpoints=endpoints)
    card['warnings'] = warnings
    return card


def _vm_card(vm, warnings):
    from netbox_netlens.graph.cards import vm_card
    card = vm_card(vm)
    card['warnings'] = warnings
    return card


def _line_cards(data, lines, cards):
    """Attach a card to every line whose `card` key has no entry yet.

    Node cards cover devices/VMs; link cards (cables, LAGs, wireless, circuits)
    were missing, so clicking a line opened an empty popover.
    """
    from netbox_netlens.graph.cards import cable_card, generic_card

    cables = {c.pk: c for c in getattr(data, 'cables', None) or []}
    for line in lines:
        card_id = line.get('card')
        if not card_id or card_id in cards:
            continue
        if card_id.startswith('cable:'):
            cable = cables.get(int(card_id.split(':', 1)[1]))
            if cable is not None:
                cards[card_id] = cable_card(cable, warnings=line.get('warnings') or [])
                continue
        cards[card_id] = generic_card(
            line, title=line.get('label') or line.get('source_label') or card_id,
            subtitle=str(line.get('kind') or 'link'), warnings=line.get('warnings') or [])
