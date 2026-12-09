"""Logical view builder (IMPLEMENTATION.md §8.2). Pure function of a Data snapshot."""
from collections import defaultdict

from netaddr import IPNetwork

from netbox_netlens.graph import TIER_COLORS
from netbox_netlens.graph.checks import orphan_vlans
from netbox_netlens.graph.colors import vlan_color
from netbox_netlens.graph.options import icon_for, is_switch, tier_for
from netbox_netlens.graph.vlans import effective_interface


def _node_id(iface):
    """Node id for an interface (device:<id> or vm:<id>)."""
    if getattr(iface, 'device_id', None):
        return f'device:{iface.device_id}'
    if getattr(iface, 'virtual_machine_id', None):
        return f'vm:{iface.virtual_machine_id}'
    return None


def _ip_node_id(ip):
    obj = ip.assigned_object
    if obj is None:
        return None
    if getattr(obj, 'device_id', None):
        return f'device:{obj.device_id}'
    if getattr(obj, 'virtual_machine_id', None):
        return f'vm:{obj.virtual_machine_id}'
    return None


def _planned(dev):
    from dcim.choices import DeviceStatusChoices
    return dev.status == DeviceStatusChoices.STATUS_PLANNED


def build_logical(data):
    """Return the §7 response dict for the logical view."""
    from netbox_netlens.graph.assembly import finalize as _finalize

    options = data.options

    # --- node VLAN membership: node_id -> set of VLAN pks ----------------------
    # §8.2 step 1: untagged + tagged; ALL ignored.
    node_vlans = defaultdict(set)
    for iface in data.interfaces:
        nid = _node_id(iface)
        if nid is None:
            continue
        eff = effective_interface(iface)
        mode = eff.mode
        if mode == 'access' and eff.untagged_vlan_id:
            node_vlans[nid].add(eff.untagged_vlan_id)
        elif mode == 'tagged':
            if eff.untagged_vlan_id:
                node_vlans[nid].add(eff.untagged_vlan_id)
            for v in eff.tagged_vlans.all():
                node_vlans[nid].add(v.pk)
        elif mode == 'q-in-q' and eff.qinq_svlan_id:
            node_vlans[nid].add(eff.qinq_svlan_id)

    # --- nodes ---------------------------------------------------------------
    nodes = []
    for dev in data.devices:
        tier = tier_for(dev)
        tier = 0 if is_switch(tier) else 3
        nodes.append({
            'id': f'device:{dev.pk}',
            'kind': 'device',
            'label': dev.name,
            'icon': icon_for(dev.role.slug if dev.role else ''),
            'tier': tier,
            'color': TIER_COLORS.get(tier, TIER_COLORS[3]),
            'planned': _planned(dev),
            'unconnected': not node_vlans.get(f'device:{dev.pk}'),
            'frame': None,
            'group': None,
            'vlans': sorted(f'vlan:{pk}' for pk in node_vlans.get(f'device:{dev.pk}', ())),
            'ip_by_vlan': {},
            'card': f'device:{dev.pk}',
        })
    for vm in data.vms:
        nodes.append({
            'id': f'vm:{vm.pk}',
            'kind': 'vm',
            'label': vm.name,
            'icon': 'vm',
            'tier': 3,
            'color': TIER_COLORS[3],
            'planned': False,
            'unconnected': not node_vlans.get(f'vm:{vm.pk}'),
            'frame': None,
            'group': None,
            'vlans': sorted(f'vlan:{pk}' for pk in node_vlans.get(f'vm:{vm.pk}', ())),
            'ip_by_vlan': {},
            'card': f'vm:{vm.pk}',
        })

    visible_ids = {n['id'] for n in nodes}

    # --- bars -------------------------------------------------------------------
    # §8.2 step 2: one bar per VLAN a node has; then IP -> most specific prefix (same VRF);
    # if that prefix has a VLAN not in the bars -> create that bar; if no VLAN -> dashed prefix bar.
    # Bar ids use the VLAN's VID (spec §7: "bar:vlan:<id>", label "VLAN 10 · users").
    vlan_by_pk = {v.pk: v for v in data.vlans}
    bars = []
    bar_ids = set()  # VLAN pks that have a bar
    prefix_bars = []  # dashed prefix bars
    prefix_bar_ids = set()

    def _vlan_bar(pk):
        if pk in bar_ids:
            return
        bar_ids.add(pk)
        vlan = vlan_by_pk.get(pk)
        bars.append({
            'id': f'bar:vlan:{vlan.vid}',
            'kind': 'vlan',
            'label': f'VLAN {vlan.vid}' + (f' · {vlan.name}' if vlan.name else ''),
            'vlan': f'vlan:{pk}',
            'prefixes': [],
            'color': vlan_color(vlan.vid),
            'dashed': False,
            'no_prefix': True,
            'warnings': [],
            'card': f'vlan:{pk}',
        })

    for nid in sorted(visible_ids):
        for vid in sorted(node_vlans.get(nid, ())):
            _vlan_bar(vid)

    # IP addresses: find the most specific prefix containing each IP (same VRF)
    prefixes_by_vrf = defaultdict(list)
    for prefix in data.prefixes:
        prefixes_by_vrf[prefix.vrf_id].append(prefix)

    for ip in data.ip_addresses:
        if ip.vrf_id is None:
            continue
        ip_net = IPNetwork(str(ip.address))
        candidates = prefixes_by_vrf.get(ip.vrf_id, [])
        # most specific prefix containing this IP
        containing = [p for p in candidates if ip_net in IPNetwork(str(p.prefix))]
        if not containing:
            continue
        best = max(containing, key=lambda p: IPNetwork(str(p.prefix)).prefixlen)
        if best.vlan_id:
            # if that prefix's VLAN isn't in the bars yet, create it
            _vlan_bar(best.vlan_id)
        else:
            # no VLAN -> dashed prefix bar
            pid = f'bar:prefix:{best.pk}'
            if pid not in prefix_bar_ids:
                prefix_bar_ids.add(pid)
                prefix_bars.append({
                    'id': pid,
                    'kind': 'prefix',
                    'label': str(best.prefix),
                    'vlan': None,
                    'prefixes': [str(best.prefix)],
                    'color': '#94a3b8',
                    'dashed': True,
                    'no_prefix': False,
                    'warnings': [],
                    'card': f'prefix:{best.pk}',
                })
    bars.extend(prefix_bars)

    # attach prefixes to VLAN bars (bar ids carry the VID, prefixes carry vlan_id = pk)
    pk_by_vid = {v.vid: v.pk for v in data.vlans}
    for bar in bars:
        if bar['kind'] != 'vlan':
            continue
        vid = int(bar['id'].split(':')[-1])
        pk = pk_by_vid.get(vid)
        attached = [str(p.prefix) for p in data.prefixes if p.vlan_id == pk]
        bar['prefixes'] = attached
        bar['no_prefix'] = not attached

    # bar order: VLAN bars by VID, then prefix bars by prefix
    bars.sort(key=lambda b: (b['kind'], b['id']))

    # --- memberships ----------------------------------------------------------------
    memberships = []
    for node in nodes:
        nid = node['id']
        for bar in bars:
            if bar['kind'] == 'vlan':
                vid = int(bar['id'].split(':')[-1])
                pk = pk_by_vid.get(vid)
                if pk in node_vlans.get(nid, ()):
                    memberships.append({
                        'id': f'm:{nid}:{bar["id"]}', 'node': nid, 'bar': bar['id'],
                        'dot': 'filled', 'card': f'm:{nid}:{bar["id"]}',
                    })
            else:
                prefixes = bar['prefixes']
                if _node_has_ip_in_prefixes(data, nid, prefixes):
                    memberships.append({
                        'id': f'm:{nid}:{bar["id"]}', 'node': nid, 'bar': bar['id'],
                        'dot': 'hollow', 'card': f'm:{nid}:{bar["id"]}',
                    })

    # --- vlans list ----------------------------------------------------------------
    vlans_out = []
    for bar in bars:
        if bar['kind'] == 'vlan':
            vid = int(bar['id'].split(':')[-1])
            pk = pk_by_vid.get(vid)
            vlan = vlan_by_pk.get(pk)
            vlans_out.append({
                'id': f'vlan:{pk}', 'vid': vlan.vid, 'name': vlan.name,
                'color': vlan_color(vlan.vid), 'prefix_card': None,
            })

    # --- orphan VLAN warning ------------------------------------------------------
    orphan = orphan_vlans(node_vlans)
    for bar in bars:
        if bar['kind'] == 'vlan':
            vid = int(bar['id'].split(':')[-1])
            pk = pk_by_vid.get(vid)
            if pk in orphan:
                bar['warnings'] = ['orphan_vlan']

    result = _finalize(data, nodes, lines=[], bars=bars, memberships=memberships,
                       vlans=vlans_out, frames=[], groups=[])
    return result


def _node_has_ip_in_prefixes(data, node_id, prefixes):
    from netaddr import IPNetwork
    if not prefixes:
        return False
    nets = [IPNetwork(p) for p in prefixes]
    for ip in data.ip_addresses:
        if _ip_node_id(ip) != node_id:
            continue
        net = IPNetwork(str(ip.address))
        if any(net in n for n in nets):
            return True
    return False