"""Consistency checks (IMPLEMENTATION.md §8.3)."""
from netbox_netlens.graph.vlans import ALL, allowed

CHECK_IDS = [
    'vlan_mismatch', 'native_vlan_mismatch', 'speed_mismatch', 'mtu_mismatch',
    'disabled_interface', 'orphan_vlan', 'vlan_without_prefix', 'ip_outside_prefix',
    'duplicate_ip', 'unconnected_device', 'planned_object',
]

ANYCAST_ROLES = {"anycast", "vip", "vrrp", "hsrp", "glbp", "carp"}


def cable_checks(a, b, speeds=None):
    """Return list of check ids for one interface<->interface line."""
    findings = []
    sa, ma = allowed(a)
    sb, mb = allowed(b)
    if ma and mb:
        va = set() if sa == ALL else set(sa)
        vb = set() if sb == ALL else set(sb)
        if va != vb:
            findings.append('vlan_mismatch')
        if (a.mode == 'tagged' and b.mode == 'tagged' and
                (a.untagged_vlan_id or None) != (b.untagged_vlan_id or None)):
            findings.append('native_vlan_mismatch')
    if speeds:
        spd_a, spd_b = speeds
        if spd_a is not None and spd_b is not None and spd_a != spd_b:
            findings.append('speed_mismatch')
        if a.mtu and b.mtu and a.mtu != b.mtu:
            findings.append('mtu_mismatch')
    if not (a.enabled and b.enabled):
        findings.append('disabled_interface')
    return findings


def orphan_vlans(node_vlan_sets):
    """VLAN ids that exactly one node has. Returns set of VLAN pks."""
    counts = {}
    for pks in node_vlan_sets.values():
        for pk in pks:
            counts[pk] = counts.get(pk, 0) + 1
    return {pk for pk, c in counts.items() if c == 1}


def vlans_without_prefix(vlan_ids, prefix_vlan_ids):
    return {v for v in vlan_ids if v not in prefix_vlan_ids}


def ips_outside_prefix(access_interfaces, vlan_prefix_map):
    """access interfaces whose VLAN has prefixes but whose IP is in none of them."""
    out = []
    for iface in access_interfaces:
        if iface.mode != 'access' or not iface.untagged_vlan_id:
            continue
        prefixes = vlan_prefix_map.get(iface.untagged_vlan_id, [])
        if not prefixes:
            continue
        from netaddr import IPNetwork
        try:
            ips = list(iface.ip_addresses.all())
        except Exception:
            ips = []
        for ip in ips:
            net = IPNetwork(str(ip.address))
            if not any(net in IPNetwork(str(p.prefix)) for p in prefixes):
                out.append((iface, ip))
    return out


def _contains(prefix, network):
    return network.network in prefix and prefix.network_address <= network.network_address <= prefix.broadcast_address


def duplicate_ips(ip_addresses):
    """Host addresses assigned to two different interfaces in the same VRF.

    Returns list of (address_str, vrf_id, [ip objects]) for duplicates with a
    non-anycast-like role.
    """
    seen = {}
    for ip in ip_addresses:
        role = getattr(ip, 'role', '') or ''
        if role in ANYCAST_ROLES:
            continue
        key = (str(ip.address.ip), ip.vrf_id)
        seen.setdefault(key, []).append(ip)
    return [(key[0], key[1], objs) for key, objs in seen.items()
            if len({o.assigned_object_id for o in objs}) > 1]

def _end_name(iface):
    dev = getattr(iface, 'device', None) or getattr(iface, 'virtual_machine', None)
    return f'{dev.name} {iface.name}' if dev is not None else str(iface)


def cable_check_messages(a, b, checks, speeds=None):
    """Plain-language explanation of each cable check id that fired on a<->b.

    Returns {check_id: message}. Used by the link cards and the findings list so
    the user sees *what* differs (VLAN 30 only on one side, 1G vs 100M, ...)
    instead of just the check name.
    """
    from django.utils.translation import gettext as _
    from netbox_netlens.graph.cards import fmt_speed, side_vlans

    an, bn = _end_name(a), _end_name(b)
    out = {}
    if 'vlan_mismatch' in checks:
        _ma, va, _na = side_vlans(a)
        _mb, vb, _nb = side_vlans(b)
        if va == 'all' or vb == 'all':
            out['vlan_mismatch'] = _('%(x)s allows all VLANs, %(y)s does not.') % {
                'x': an if va == 'all' else bn, 'y': bn if va == 'all' else an}
        else:
            only_a = sorted(set(va) - set(vb))
            only_b = sorted(set(vb) - set(va))
            parts = []
            if only_a:
                parts.append(_('VLAN %(vids)s only on %(end)s') % {
                    'vids': ', '.join(map(str, only_a)), 'end': an})
            if only_b:
                parts.append(_('VLAN %(vids)s only on %(end)s') % {
                    'vids': ', '.join(map(str, only_b)), 'end': bn})
            out['vlan_mismatch'] = '; '.join(parts) + '.' if parts else _('VLAN sets differ.')
    if 'native_vlan_mismatch' in checks:
        _ma, _va, na = side_vlans(a)
        _mb, _vb, nb = side_vlans(b)
        out['native_vlan_mismatch'] = _('Native VLAN %(x)s on %(a)s vs %(y)s on %(b)s.') % {
            'x': na if na is not None else _('none'), 'a': an,
            'y': nb if nb is not None else _('none'), 'b': bn}
    if 'speed_mismatch' in checks and speeds:
        out['speed_mismatch'] = _('%(x)s on %(a)s vs %(y)s on %(b)s.') % {
            'x': fmt_speed(speeds[0]), 'a': an, 'y': fmt_speed(speeds[1]), 'b': bn}
    if 'mtu_mismatch' in checks:
        out['mtu_mismatch'] = _('MTU %(x)s on %(a)s vs %(y)s on %(b)s.') % {
            'x': a.mtu, 'a': an, 'y': b.mtu, 'b': bn}
    if 'disabled_interface' in checks:
        off = [n for n, i in ((an, a), (bn, b)) if not i.enabled]
        out['disabled_interface'] = _('%(ends)s is disabled.') % {'ends': ' / '.join(off)}
    return out
