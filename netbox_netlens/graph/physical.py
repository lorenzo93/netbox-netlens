"""Physical view builder (IMPLEMENTATION.md §8.1). Pure function of a Data snapshot."""
from collections import defaultdict


from netbox_netlens.graph import TIER_COLORS
from netbox_netlens.graph.checks import cable_check_messages, cable_checks
from netbox_netlens.graph.colors import vlan_color
from netbox_netlens.graph.grouping import group_end_devices
from netbox_netlens.graph.options import icon_for, tier_for
from netbox_netlens.graph.speed import lag_width, parse_speed, width_for
from netbox_netlens.graph.vlans import carried, untagged_carried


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
    device_ips = _device_ips(data)
    # Two sites can each have an "fw-1": those boxes show their site too.
    from collections import Counter
    name_count = Counter(d.name for d in data.devices)
    for dev in data.devices:
        tier = tier_for(dev)
        primary_ip = str(dev.primary_ip4.address) if dev.primary_ip4 else (
            str(dev.primary_ip6.address) if dev.primary_ip6 else '')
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
            'ip_by_vlan': device_ips.get(dev.pk, {}).get('by_vlan', {}),
            'ip_count': device_ips.get(dev.pk, {}).get('count', 0),
            'primary_ip': primary_ip,
            # What the "IP addresses" switch shows: the primary IP, else the
            # first IP on one of the device's interfaces (many NetBox setups
            # never set a primary IP).
            'ip': primary_ip or device_ips.get(dev.pk, {}).get('first', ''),
            'card': f'device:{dev.pk}',
            # Second line in the box: the site, when the name alone is ambiguous.
            'detail': dev.site.name if name_count[dev.name] > 1 and dev.site_id else None,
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
    # line_meta keeps the interface objects behind each line so the link cards
    # and the check messages can describe both ends (never serialized).
    seen_line_ids = set()
    line_meta = {}
    for iface in data.interfaces:
        endpoints = data.endpoints.get(iface.pk)
        if not endpoints:
            continue
        path = iface.path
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
            carried_pks = carried(a, b, device_vlan_ids.get(a.device_id, set()),
                                  device_vlan_ids.get(b.device_id, set()))
            spd_a, spd_b = parse_speed(a), parse_speed(b)
            checks = cable_checks(a, b, speeds=(spd_a, spd_b))
            planned = _any_cable_planned(cable_ids, cables=data.cables)
            lines.append({
                'id': line_id,
                'kind': 'cable',
                'source': f'device:{a.device_id}',
                'target': f'device:{b.device_id}',
                # Each label belongs to its own end (a is the source, b the
                # target); `end` may be either of them after _ordered().
                'source_label': a.name,
                'target_label': b.name,
                'label': None,
                'speed_kbps': _line_speed(spd_a, spd_b),
                'width': width_for(_line_speed(spd_a, spd_b)),
                'planned': planned,
                'vlans': sorted(f'vlan:{pk}' for pk in carried_pks),
                # VLANs sent untagged on this link (access / native); the
                # other carried VLANs are tagged (trunk).
                'untagged_vlans': sorted(f'vlan:{pk}' for pk in untagged_carried(a, b, carried_pks)),
                'warnings': checks,
                'card': line_id,
            })
            line_meta[line_id] = {
                'a': a, 'b': b, 'cables': cable_ids, 'members': None,
                'messages': cable_check_messages(a, b, checks, speeds=(spd_a, spd_b)),
            }

    # --- LAG collapse --------------------------------------------------------------
    _collapse_lags(data, lines, line_meta)

    # --- VMs ------------------------------------------------------------------------
    _add_vms(data, nodes, lines, node_vlan_pks)

    # --- VPN tunnels (and their endpoints outside the drawing) ------------------------
    from netbox_netlens.graph.tunnels import add_tunnels
    tunnel_cards = {}
    add_tunnels(data, nodes, lines, tunnel_cards)

    # --- unconnected -------------------------------------------------------------------
    # "Unconnected" means no cable at all (same rule as the unconnected_device
    # finding), not "no line drawn": a search for one device must still draw
    # it even though its peers are out of scope.
    # A VM's "runs on" line is no cable: a VM is drawn when its host is.
    connected = set()
    for line in lines:
        if line['kind'] == 'vm':
            continue
        connected.add(line['source'])
        connected.add(line['target'])
    for iface in data.interfaces:
        if getattr(iface, 'device_id', None) and data.endpoints.get(iface.pk):
            connected.add(f'device:{iface.device_id}')
    for node in nodes:
        node['unconnected'] = node['id'] not in connected
    for node in nodes:
        if node['kind'] == 'vm' and node['unconnected']:
            node['unconnected'] = node['host'] not in connected
    if not options.get('show_unconnected'):
        nodes = [n for n in nodes if not n['unconnected']]
    node_ids = {n['id'] for n in nodes}
    lines = [l for l in lines if l['source'] in node_ids and l['target'] in node_ids]

    # --- grouping ----------------------------------------------------------------------------
    # A tunnel is not where an end device hangs off: group by cables only.
    groups = group_end_devices(nodes, [l for l in lines if l['kind'] not in ('tunnel', 'vm')])
    groups += _group_vms(nodes, lines)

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

    extra_cards = _link_cards(data, lines, line_meta, vlans_out)
    extra_cards.update(tunnel_cards)
    nodes_by_id = {n['id']: n for n in nodes}
    from netbox_netlens.graph.cards import group_card
    for group in groups:
        extra_cards[group['id']] = group_card(group, nodes_by_id)
    messages = {lid: meta.get('messages') or {} for lid, meta in line_meta.items()}
    result = _finalize(data, nodes, lines, bars=[], memberships=[], vlans=vlans_out,
                       frames=frames, groups=groups, extra_cards=extra_cards,
                       line_messages=messages)
    return result


def _device_ips(data):
    """device pk -> {'first': ip, 'count': n, 'by_vlan': {'vlan:<vid>': ip}}.

    `first` is IPv4 before IPv6, then by interface name and address. An IP
    belongs to a VLAN through, in order: the most specific prefix holding it
    that has a VLAN; an SVI named like "Vlan99"; the interface's access
    VLAN; for a host port, the access VLAN of the switch port it is cabled
    to. With a VLAN chip selected, the box shows the IP in that VLAN.
    """
    import re
    from django.contrib.contenttypes.models import ContentType
    from dcim.models import Interface
    iface_ct_id = ContentType.objects.get_for_model(Interface).pk
    iface_by_pk = {i.pk: i for i in data.interfaces if getattr(i, 'device_id', None)}
    vid_by_pk = {v.pk: v.vid for v in data.vlans}
    vlan_prefixes = sorted((p for p in data.prefixes if p.vlan_id),
                           key=lambda p: -p.prefix.prefixlen)

    def vid_for(ip, iface):
        for prefix in vlan_prefixes:
            if (prefix.vrf_id in (None, ip.vrf_id) and ip.address.version == prefix.prefix.version
                    and ip.address.ip in prefix.prefix):
                return vid_by_pk.get(prefix.vlan_id)
        svi = re.fullmatch(r'(?i)vlan\s*(\d+)', iface.name or '')
        if svi:
            return int(svi.group(1))
        if iface.mode == 'access' and iface.untagged_vlan_id:
            return vid_by_pk.get(iface.untagged_vlan_id)
        if not iface.mode:
            for peer in data.endpoints.get(iface.pk) or ():
                if getattr(peer, 'mode', None) == 'access' and peer.untagged_vlan_id:
                    return vid_by_pk.get(peer.untagged_vlan_id)
        return None

    found = defaultdict(list)
    for ip in data.ip_addresses:
        if ip.assigned_object_type_id != iface_ct_id:
            continue
        iface = iface_by_pk.get(ip.assigned_object_id)
        if iface is not None:
            found[iface.device_id].append((ip.address.version, iface.name, int(ip.address.ip), ip, iface))
    out = {}
    for dev_id, items in found.items():
        items.sort(key=lambda t: t[:3])
        by_vlan = {}
        for *_, ip, iface in items:
            vid = vid_for(ip, iface)
            if vid is not None:
                by_vlan.setdefault(f'vlan:{vid}', str(ip.address))
        out[dev_id] = {'first': str(items[0][3].address), 'count': len(items), 'by_vlan': by_vlan}
    return out


def _link_cards(data, lines, line_meta, vlans_out):
    from netbox_netlens.graph.cards import link_card
    cable_by_id = {c.pk: c for c in data.cables}
    cards = {}
    for line in lines:
        meta = line_meta.get(line['id'])
        if meta is None:
            continue
        cards[line['card']] = link_card(
            line, meta['a'], meta['b'],
            cables=[cable_by_id[c] for c in meta['cables'] if c in cable_by_id],
            members=meta.get('members'), messages=meta.get('messages'))
    return cards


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


def _collapse_lags(data, lines, line_meta=None):
    """Replace per-member LAG lines with one line per LAG pair (§8.1 step 4).

    Lines are grouped by the pair of LAG interfaces their two ends belong to,
    so plain (non-LAG) parallel cables between the same two devices are kept
    as separate lines instead of being swallowed by the LAG.
    """
    line_meta = line_meta if line_meta is not None else {}
    by_pair = defaultdict(list)
    for line in lines:
        if line['kind'] != 'cable':
            continue
        meta = line_meta.get(line['id'])
        if meta is not None:
            a, b = meta['a'], meta['b']
        else:
            a = _iface_by_name(data, line['source'], line['source_label'])
            b = _iface_by_name(data, line['target'], line['target_label'])
        if a is None or b is None or not a.lag_id or not b.lag_id:
            continue
        by_pair[(a.lag_id, b.lag_id)].append((line, a, b))

    iface_by_pk = {i.pk: i for i in data.interfaces}
    for (lag_a_id, lag_b_id), group in by_pair.items():
        if len(group) < 2:
            continue
        line_id = f"lag:{min(lag_a_id, lag_b_id)}:{max(lag_a_id, lag_b_id)}"
        if any(l['id'] == line_id for l in lines):
            continue
        first, src_if, tgt_if = group[0]
        lag_a = iface_by_pk.get(lag_a_id) or src_if.lag
        lag_b = iface_by_pk.get(lag_b_id) or tgt_if.lag
        member_speeds = [parse_speed(i) for _l, i, _j in group]
        spd = sum(s for s in member_speeds if s) or None
        member_ids = {l['id'] for l, _a, _b in group}
        lines[:] = [l for l in lines if l['id'] not in member_ids]
        warnings = sorted({w for l, _a, _b in group for w in l['warnings']})
        # VLAN checks describe the LAG interfaces themselves; per-member
        # checks (speed, MTU, disabled) keep the member's own message.
        messages = {}
        if lag_a is not None and lag_b is not None:
            messages.update(cable_check_messages(
                lag_a, lag_b, [w for w in warnings if w in ('vlan_mismatch', 'native_vlan_mismatch')]))
        for l, _a, _b in group:
            for check, msg in (line_meta.get(l['id'], {}).get('messages') or {}).items():
                messages.setdefault(check, msg)
        lines.append({
            'id': line_id,
            'kind': 'lag',
            'source': first['source'],
            'target': first['target'],
            'source_label': lag_a.name if lag_a else src_if.name,
            'target_label': lag_b.name if lag_b else tgt_if.name,
            'label': lag_a.name if lag_a else None,
            'speed_kbps': spd,
            'width': lag_width(member_speeds),
            'planned': any(l['planned'] for l, _a, _b in group),
            'vlans': sorted({v for l, _a, _b in group for v in l['vlans']}),
            'untagged_vlans': sorted({v for l, _a, _b in group for v in l.get('untagged_vlans', [])}),
            'warnings': warnings,
            'card': line_id,
            'members': len(group),
        })
        line_meta[line_id] = {
            'a': lag_a or src_if, 'b': lag_b or tgt_if,
            'cables': sorted({c for l, _a, _b in group for c in line_meta.get(l['id'], {}).get('cables', [])}),
            'members': [f'{a.name}↔{b.name}' for _l, a, b in group],
            'messages': messages,
        }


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


def _add_vms(data, nodes, lines, node_vlan_pks):
    """A node per VM that runs on a drawn device, and a "runs on" line
    (kind `vm`) from its host. The drawing's VM switch shows or hides them."""
    if not data.options.get('show_vms'):
        return
    drawn = {n['id'] for n in nodes}
    for vm in data.vms:
        host = f'device:{getattr(vm, "nl_host", None) or vm.device_id}'
        if host not in drawn:
            continue
        primary = vm.primary_ip4 or vm.primary_ip6
        nodes.append({
            'id': f'vm:{vm.pk}',
            'kind': 'vm',
            'label': vm.name,
            'icon': 'vm',
            'role_name': vm.role.name if vm.role_id else '',
            'tier': 3,
            'color': TIER_COLORS[3],
            'planned': vm.status == 'planned',
            'unconnected': False,
            'frame': None,
            'group': None,
            'host': host,
            'vlans': sorted(f'vlan:{pk}' for pk in node_vlan_pks.get(f'vm:{vm.pk}', ())),
            'ip_by_vlan': {},
            'ip': str(primary.address) if primary else '',
            'primary_ip': str(primary.address) if primary else '',
            'card': f'vm:{vm.pk}',
        })
        lines.append({
            'id': f'vmhost:{vm.pk}',
            'kind': 'vm',
            'source': host,
            'target': f'vm:{vm.pk}',
            'source_label': None,
            'target_label': None,
            'speed_kbps': None,
            'width': 1,
            'planned': vm.status == 'planned',
            'vlans': [],
            'untagged_vlans': [],
            'warnings': [],
            'card': f'vm:{vm.pk}',
        })


def _group_vms(nodes, lines, threshold=None):
    """Collapse the VMs of a host with more than `group_threshold` of them
    into one group node ("12 VMs"), like end devices under a switch."""
    from django.utils.translation import gettext as _
    from netbox_netlens.settings import get_setting
    if threshold is None:
        threshold = get_setting('group_threshold')
    by_host = defaultdict(list)
    for node in nodes:
        if node['kind'] == 'vm' and node.get('host'):
            by_host[node['host']].append(node)
    groups = []
    for host, members in sorted(by_host.items()):
        if len(members) <= threshold:
            continue
        group_id = f'group:vms:{host}'
        groups.append({
            'id': group_id,
            'parent': host,
            'label': _('%(n)d VMs') % {'n': len(members)},
            'members': sorted(m['id'] for m in members),
            'vms': True,
        })
        for m in members:
            m['group'] = group_id
    return groups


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
    """One chip per VLAN a node carries, ordered by VID.

    Two sites can each have their own VLAN 10 "users": they are different
    VLANs, so each keeps its chip, and chips that would read the same (same
    VID and name) say whose they are (`qualifier`: the site, else the VLAN
    group, else the id). When any chip needs that, every chip shows its site
    (or group). `key` is what selecting the chip puts in the URL:
    `vlan:<vid>` while the VID is unique in the drawing, else
    `vlan:<vid>@<site slug>` (or `vlan:<vid>#<id>`) so a click selects that
    VLAN only.
    """
    from collections import Counter

    carried_pks = set()
    for pks in node_vlan_pks.values():
        carried_pks |= set(pks)
    by_pk = {v.pk: v for v in data.vlans}
    vlans = [by_pk[pk] for pk in carried_pks if pk in by_pk]
    per_vid = Counter(v.vid for v in vlans)
    per_label = Counter((v.vid, v.name) for v in vlans)
    per_site = Counter((v.vid, v.site_id) for v in vlans)
    # Once one chip needs its site to be told apart, every chip shows its
    # site, so the bar reads consistently.
    label_all = any(n > 1 for n in per_label.values())
    chips = []
    for vlan in vlans:
        site = vlan.site if vlan.site_id else None
        group = vlan.group if getattr(vlan, 'group_id', None) else None
        if per_vid[vlan.vid] == 1:
            key = f'vlan:{vlan.vid}'
        elif site is not None and per_site[(vlan.vid, vlan.site_id)] == 1:
            key = f'vlan:{vlan.vid}@{site.slug}'
        else:
            key = f'vlan:{vlan.vid}#{vlan.pk}'
        qualifier = None
        if per_label[(vlan.vid, vlan.name)] > 1:
            if site is not None and per_site[(vlan.vid, vlan.site_id)] == 1:
                qualifier = site.name
            elif group is not None:
                qualifier = group.name
            else:
                qualifier = f'#{vlan.pk}'
        elif label_all:
            qualifier = site.name if site is not None else (group.name if group is not None else None)
        chips.append({
            'id': f'vlan:{vlan.pk}',
            'key': key,
            'vid': vlan.vid,
            'name': vlan.name,
            'site': site.name if site is not None else None,
            'qualifier': qualifier,
            'color': vlan_color(vlan.vid),
            'prefix_card': None,
        })
    return chips  # sorted by finalize()


def _frame_for(node, frames):
    return node.get('frame')
