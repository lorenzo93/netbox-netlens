"""Physical view builder (IMPLEMENTATION.md §8.1). Pure function of a Data snapshot."""
from collections import defaultdict

from django.utils.translation import gettext as _

from netbox_netlens.graph import TIER_COLORS
from netbox_netlens.graph.checks import cable_checks
from netbox_netlens.graph.colors import vlan_color
from netbox_netlens.graph.grouping import group_end_devices
from netbox_netlens.graph.options import icon_for, is_switch, tier_for
from netbox_netlens.graph.speed import lag_width, parse_speed, width_for
from netbox_netlens.graph.vlans import carried


def _is_planned(dev):
    from dcim.choices import DeviceStatusChoices
    return dev.status == DeviceStatusChoices.STATUS_PLANNED


def _cable_ids_of(path):
    """Cable ids present in a CablePath's step list (path is a list of steps of "ct:id" strings)."""
    from dcim.models import Cable
    from django.contrib.contenttypes.models import ContentType
    cable_ct = ContentType.objects.get_for_model(Cable)
    ids = []
    for step in path.path:
        for node in step:
            # node is "ct_id:object_id"
            parts = str(node).split(':')
            if len(parts) != 2:
                continue
            ct_id, obj_id = parts
            if int(ct_id) == cable_ct.id:
                ids.append(int(obj_id))
    return sorted(set(ids))


def _ordered(a, b):
    """Deterministic order of two endpoints: (device_id, pk)."""
    ka = (getattr(a, 'device_id', None) or 0, a.pk)
    kb = (getattr(b, 'device_id', None) or 0, b.pk)
    return (a, b) if ka <= kb else (b, a)


def _line_speed(spd_a, spd_b):
    if spd_a is None:
        return spd_b
    if spd_b is None:
        return spd_a
    return max(spd_a, spd_b)


def build_physical(data):
    """Return the full §7 response dict for the physical view."""
    from netbox_netlens.graph.assembly import finalize as _finalize

    options = data.options
    device_by_id = {d.pk: d for d in data.devices}
    nodes = []
    lines = []

    # --- per-node VLAN sets (for the chip highlight/dim in the single view) --------
    # Same rules the logical view uses (untagged + tagged + q-in-q SVLAN), so a
    # selected VLAN chip dims the nodes and links that do not carry it, exactly
    # like the prototype's Physical view.
    from netbox_netlens.graph.assembly import _node_vlan_sets as _nl_sets
    node_vlan_pks = _nl_sets(data, ifaces=list(data.interfaces))

    # --- device nodes ----------------------------------------------------------
    for dev in data.devices:
        tier = tier_for(dev)
        nodes.append({
            'id': f'device:{dev.pk}',
            'kind': 'device',
            'label': dev.name,
            'icon': icon_for(dev.role.slug if dev.role else ''),
            'role_name': dev.role.name if dev.role else '',
            'tier': tier,
            'color': TIER_COLORS.get(tier, TIER_COLORS[3]),
            'planned': _is_planned(dev),
            'unconnected': False,
            'frame': None,
            'group': None,
            'vlans': sorted(f'vlan:{pk}' for pk in node_vlan_pks.get(f'device:{dev.pk}', ())),
            'ip_by_vlan': {},
            'primary_ip': str(dev.primary_ip4.address) if dev.primary_ip4 else (
                str(dev.primary_ip6.address) if dev.primary_ip6 else ''),
            'card': f'device:{dev.pk}',
        })

    # --- device VLAN membership sets (for ALL expansion) ---------------------------
    device_vlan_ids = defaultdict(set)
    for iface in data.interfaces:
        if not getattr(iface, 'device_id', None):
            continue
        if iface.untagged_vlan_id:
            device_vlan_ids[iface.device_id].add(iface.untagged_vlan_id)
        for v in iface.tagged_vlans.all():
            device_vlan_ids[iface.device_id].add(v.pk)

    # --- lines from complete cable paths -----------------------------------------
    cable_by_id = {c.pk: c for c in data.cables}
    seen_line_ids = set()
    path_cables = defaultdict(set)  # line_id -> set of cable ids, for the card
    for iface in data.interfaces:
        path = iface.path
        if path is None or not path.is_complete:
            continue
        endpoints = iface.connected_endpoints
        if not endpoints:
            continue
        for end in endpoints:
            end_dev_id = getattr(getattr(end, 'device', None), 'pk', None)
            if end_dev_id is None or end_dev_id not in device_by_id:
                continue
            a, b = _ordered(iface, end)
            cable_ids = _cable_ids_of(path)
            line_id = (f'cable:{cable_ids[0]}' if len(cable_ids) == 1
                       else f'path:{a.pk}:{b.pk}')
            if line_id in seen_line_ids:
                continue
            seen_line_ids.add(line_id)
            path_cables[line_id] = set(cable_ids)
            carried_pks = carried(iface, end, device_vlan_ids.get(iface.device_id, set()),
                                  device_vlan_ids.get(end_dev_id, set()))
            spd_a, spd_b = parse_speed(iface), parse_speed(end)
            checks = cable_checks(iface, end, speeds=(spd_a, spd_b))
            planned = _any_cable_planned(cable_ids, cables=data.cables)
            lines.append({
                'id': line_id,
                'kind': 'cable',
                'source': f'device:{a.device_id}',
                'target': f'device:{b.device_id}',
                'source_label': a.name,
                'target_label': end.name if hasattr(end, 'name') else str(end),
                'label': None,
                'speed_kbps': _line_speed(spd_a, spd_b),
                'width': width_for(_line_speed(spd_a, spd_b)),
                'planned': planned,
                'vlans': sorted(f'vlan:{pk}' for pk in carried_pks),
                'warnings': checks,
                'card': line_id,
            })

    # --- LAG collapse --------------------------------------------------------------
    _collapse_lags(data, lines)

    # --- VMs ------------------------------------------------------------------------
    _add_vms(data, nodes, lines)

    # --- unconnected -------------------------------------------------------------------
    connected = set()
    for line in lines:
        connected.add(line['source'])
        connected.add(line['target'])
    for node in nodes:
        node['unconnected'] = node['id'] not in connected
    if not options.get('show_unconnected'):
        nodes = [n for n in nodes if not n['unconnected']]
    node_ids = {n['id'] for n in nodes}
    lines = [l for l in lines if l['source'] in node_ids and l['target'] in node_ids]

    # --- grouping ----------------------------------------------------------------------------
    groups = group_end_devices(nodes, lines)

    # --- frames -------------------------------------------------------------------------------
    frames = []
    if options.get('group_locations'):
        frames = _frames(data, nodes)
        for node in nodes:
            node['frame'] = _frame_for(node, frames)

    # --- the chip list (single-visualization view) --------------------------------
    # The VLAN chips highlight/dim links and nodes exactly like the prototype's
    # Physical view, so they must exist here too: one per VLAN any node carries.
    vlans_out = _chip_list(data, node_vlan_pks)

    result = _finalize(data, nodes, lines, bars=[], memberships=[], vlans=vlans_out,
                       frames=frames, groups=groups)
    return result


def _any_cable_planned(cable_ids, cables=None):
    from dcim.choices import LinkStatusChoices
    if not cable_ids:
        return False
    if cables is not None:
        return any(c.pk in set(cable_ids) and c.status == LinkStatusChoices.STATUS_PLANNED
                   for c in cables)
    from dcim.models import Cable
    return Cable.objects.filter(
        id__in=cable_ids, status=LinkStatusChoices.STATUS_PLANNED,
    ).exists()


def _collapse_lags(data, lines):
    """Replace per-member LAG lines with one line per LAG pair (§8.1 step 4)."""
    lag_pairs = defaultdict(list)
    for line in lines:
        if line['kind'] != 'cable':
            continue
        src = line['source'].split(':')
        tgt = line['target'].split(':')
        if len(src) != 2 or len(tgt) != 2 or src[0] != 'device' or tgt[0] != 'device':
            continue
        lag_pairs[(src[1], tgt[1])].append(line)

    device_vlan_ids = defaultdict(set)
    for iface in data.interfaces:
        if not getattr(iface, 'device_id', None):
            continue
        if iface.untagged_vlan_id:
            device_vlan_ids[iface.device_id].add(iface.untagged_vlan_id)
        for v in iface.tagged_vlans.all():
            device_vlan_ids[iface.device_id].add(v.pk)

    for (src_id, tgt_id), group in lag_pairs.items():
        if len(group) < 2:
            continue
        first = group[0]
        src_if = _iface_by_name(data, first['source'], first['source_label'])
        tgt_if = _iface_by_name(data, first['target'], first['target_label'])
        if src_if is None or tgt_if is None:
            continue
        if src_if.lag_id is None or tgt_if.lag_id is None:
            continue
        line_id = f"lag:{min(src_if.lag_id, tgt_if.lag_id)}:{max(src_if.lag_id, tgt_if.lag_id)}"
        if any(l['id'] == line_id for l in lines):
            continue
        lag_a = next((i for i in data.interfaces if i.pk == src_if.lag_id), None)
        lag_b = next((i for i in data.interfaces if i.pk == tgt_if.lag_id), None)
        spd = _line_speed(parse_speed(lag_a) if lag_a else None,
                          parse_speed(lag_b) if lag_b else None)
        member_ids = {l['id'] for l in group}
        lines[:] = [l for l in lines if l['id'] not in member_ids]
        lines.append({
            'id': line_id,
            'kind': 'lag',
            'source': first['source'],
            'target': first['target'],
            'source_label': src_if.lag.name if src_if.lag else src_if.name,
            'target_label': tgt_if.lag.name if tgt_if.lag else tgt_if.name,
            'label': src_if.lag.name if src_if.lag else None,
            'speed_kbps': spd,
            'width': lag_width([parse_speed(i) for i in (lag_a, lag_b) if i is not None]),
            'planned': any(l['planned'] for l in group),
            'vlans': sorted({v for l in group for v in l['vlans']}),
            'warnings': sorted({w for l in group for w in l['warnings']}),
            'card': line_id,
        })


def _iface_by_name(data, node_id, name):
    if not node_id.startswith('device:'):
        return None
    try:
        dev_id = int(node_id.split(':')[1])
    except ValueError:
        return None
    for iface in data.interfaces:
        if getattr(iface, 'device_id', None) == dev_id and iface.name == name:
            return iface
    return None


def _add_vms(data, nodes, lines):
    if not data.options.get('show_vms'):
        return
    for vm in data.vms:
        nodes.append({
            'id': f'vm:{vm.pk}',
            'kind': 'vm',
            'label': vm.name,
            'icon': 'vm',
            'tier': 3,
            'color': TIER_COLORS[3],
            'planned': False,
            'unconnected': True,
            'frame': None,
            'group': None,
            'vlans': [],
            'ip_by_vlan': {},
            'card': f'vm:{vm.pk}',
        })


def _frames(data, nodes):
    frames = []
    seen = set()
    for node in nodes:
        if node['kind'] != 'device':
            continue
        dev = next((d for d in data.devices if f'device:{d.pk}' == node['id']), None)
        if dev is None:
            continue
        if dev.rack_id:
            frame_id = f'rack:{dev.rack_id}'
            label = dev.rack.name if dev.rack else frame_id
        elif dev.location_id:
            frame_id = f'location:{dev.location_id}'
            label = dev.location.name if dev.location else frame_id
        elif dev.site_id:
            frame_id = f'site:{dev.site_id}'
            label = dev.site.name if dev.site else frame_id
        else:
            continue
        node['frame'] = frame_id
        if frame_id not in seen:
            seen.add(frame_id)
            frames.append({'id': frame_id, 'kind': 'site', 'label': label})
    return frames


def _chip_list(data, node_vlan_pks):
    """One chip entry per VLAN a node actually carries (prototype chip order)."""
    from netbox_netlens.graph.colors import vlan_color

    carried_pks = set()
    for pks in node_vlan_pks.values():
        carried_pks |= set(pks)
    by_pk = {v.pk: v for v in data.vlans}
    chips = []
    for pk in sorted(carried_pks):
        vlan = by_pk.get(pk)
        if vlan is None:
            continue
        chips.append({
            'id': f'vlan:{vlan.pk}',
            'vid': vlan.vid,
            'name': vlan.name,
            'color': vlan_color(vlan.vid),
            'prefix_card': None,
        })
    return chips


def _frame_for(node, frames):
    return node.get('frame')