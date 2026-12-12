"""VPN tunnels (NetBox `vpn.Tunnel`) as links between the drawn devices.

A tunnel is not a cable: it has two or more terminations, each on a device
interface or a VM interface. Every tunnel with at least one termination on a
drawn device becomes one line per pair of endpoints:

* point-to-point (peers): one line between the two ends;
* hub-and-spoke: one line from each hub to each spoke (never spoke-spoke).

An endpoint that is not in the drawing (another site, a VM, a filtered-out
device) becomes a small "external" box, so the far end of a site-to-site VPN
is visible. A line with no drawn device at either end is not drawn.
"""
from django.contrib.contenttypes.models import ContentType
from django.utils.translation import gettext as _

from netbox_netlens.graph import TIER_COLORS


def load_tunnels(data, user, device_iface_ids):
    """Fill data.tunnels / data.tunnel_terminations (each termination gets
    `nl_iface`: its interface, with `device` or `virtual_machine` loaded, or
    None when the user may not see it)."""
    try:
        from vpn.models import Tunnel, TunnelTermination
    except ImportError:  # pragma: no cover - NetBox without the VPN app
        return
    from dcim.models import Interface
    from virtualization.models import VMInterface

    iface_ct = ContentType.objects.get_for_model(Interface)
    vm_iface_ct = ContentType.objects.get_for_model(VMInterface)
    tunnel_ids = (TunnelTermination.objects
                  .filter(termination_type=iface_ct, termination_id__in=list(device_iface_ids))
                  .values_list('tunnel_id', flat=True))
    tunnels = list(Tunnel.objects.restrict(user, 'view')
                   .filter(pk__in=set(tunnel_ids))
                   .select_related('group', 'ipsec_profile', 'tenant'))
    if not tunnels:
        return
    terms = list(TunnelTermination.objects
                 .filter(tunnel__in=[t.pk for t in tunnels])
                 .select_related('outside_ip')
                 .order_by('tunnel_id', 'pk'))

    loaded = {i.pk: i for i in data.interfaces if getattr(i, 'device_id', None)}
    want_if = {t.termination_id for t in terms
               if t.termination_type_id == iface_ct.pk and t.termination_id not in loaded}
    want_vm = {t.termination_id for t in terms if t.termination_type_id == vm_iface_ct.pk}
    dev_ifaces = dict(loaded)
    if want_if:
        for i in (Interface.objects.restrict(user, 'view').filter(pk__in=want_if)
                  .select_related('device__site', 'device__role')):
            dev_ifaces[i.pk] = i
    vm_ifaces = {}
    if want_vm:
        for i in (VMInterface.objects.restrict(user, 'view').filter(pk__in=want_vm)
                  .select_related('virtual_machine__site', 'virtual_machine__role')):
            vm_ifaces[i.pk] = i
    for t in terms:
        if t.termination_type_id == iface_ct.pk:
            t.nl_iface = dev_ifaces.get(t.termination_id)
        elif t.termination_type_id == vm_iface_ct.pk:
            t.nl_iface = vm_ifaces.get(t.termination_id)
        else:
            t.nl_iface = None
    data.tunnels = sorted(tunnels, key=lambda t: t.pk)
    data.tunnel_terminations = terms


def _owner(iface):
    """('device'|'vm', object) behind an interface."""
    if getattr(iface, 'device_id', None):
        return 'device', iface.device
    return 'vm', iface.virtual_machine


def _encapsulation(tunnel):
    return tunnel.get_encapsulation_display() if tunnel.encapsulation else ''


# Short protocol names for the label on the drawing (the card has NetBox's).
SHORT_ENCAP = {
    'gre': 'GRE', 'ipsec-tunnel': 'IPsec', 'ipsec-transport': 'IPsec', 'ip-ip': 'IP-in-IP',
    'wireguard': 'WireGuard', 'openvpn': 'OpenVPN', 'l2tp': 'L2TP', 'pptp': 'PPTP',
}


def _pairs(terms):
    hubs = [t for t in terms if t.role == 'hub']
    if hubs:
        others = [t for t in terms if t.role != 'hub']
        return [(h, o) for h in hubs for o in others]
    return [(terms[i], terms[j]) for i in range(len(terms)) for j in range(i + 1, len(terms))]


def add_tunnels(data, nodes, lines, extra_cards):
    """Append tunnel lines (and external endpoint nodes) to the physical view."""
    tunnels = getattr(data, 'tunnels', None) or []
    if not tunnels:
        return
    drawn = {n['id'] for n in nodes}
    terms_by_tunnel = {}
    for t in data.tunnel_terminations:
        if t.nl_iface is not None:
            terms_by_tunnel.setdefault(t.tunnel_id, []).append(t)

    externals = {}

    def node_for(term):
        kind, obj = _owner(term.nl_iface)
        local = f'{kind}:{obj.pk}'
        if local in drawn:
            return local
        ext_id = f'ext:{kind}:{obj.pk}'
        if ext_id not in externals:
            site = getattr(obj, 'site', None)
            externals[ext_id] = {
                'id': ext_id,
                'kind': 'external',
                'label': obj.name,
                'icon': 'vm' if kind == 'vm' else 'router',
                'role_name': obj.role.name if getattr(obj, 'role', None) else '',
                'tier': 3,
                'color': TIER_COLORS[3],
                'planned': False,
                'unconnected': False,
                'frame': None,
                'group': None,
                'vlans': [],
                'ip_by_vlan': {},
                # The box's second line: where the far end lives.
                'detail': site.name if site is not None else _('Outside this drawing'),
                'card': ext_id,
                'tunnels': [],
            }
            extra_cards[ext_id] = _external_card(obj, kind)
        return ext_id

    for tunnel in tunnels:
        terms = terms_by_tunnel.get(tunnel.pk, [])
        encap = SHORT_ENCAP.get(tunnel.encapsulation) or _encapsulation(tunnel)
        label = f'{tunnel.name} · {encap}' if encap else tunnel.name
        drew = False
        for a, b in _pairs(terms):
            a_local = f'{_owner(a.nl_iface)[0]}:{_owner(a.nl_iface)[1].pk}' in drawn
            b_local = f'{_owner(b.nl_iface)[0]}:{_owner(b.nl_iface)[1].pk}' in drawn
            if not (a_local or b_local):
                continue
            if not a_local:  # the drawn end first
                a, b = b, a
            src, tgt = node_for(a), node_for(b)
            if src == tgt:
                continue
            for end in (src, tgt):
                if end in externals and tunnel.name not in externals[end]['tunnels']:
                    externals[end]['tunnels'].append(tunnel.name)
            lines.append({
                'id': f'tunnel:{tunnel.pk}:{a.pk}:{b.pk}',
                'kind': 'tunnel',
                'source': src,
                'target': tgt,
                'source_label': a.nl_iface.name,
                'target_label': b.nl_iface.name,
                'label': label,
                'speed_kbps': None,
                'width': 2,
                'planned': tunnel.status == 'planned',
                'disabled': tunnel.status == 'disabled',
                'vlans': [],
                'untagged_vlans': [],
                'warnings': [],
                'card': f'tunnel:{tunnel.pk}',
            })
            drew = True
        if drew:
            extra_cards[f'tunnel:{tunnel.pk}'] = tunnel_card(tunnel, terms)
    for ext in externals.values():
        extra_cards[ext['id']]['fields'].append(
            {'label': _('Tunnels'), 'value': ', '.join(ext.pop('tunnels'))})
        nodes.append(ext)


def _external_card(obj, kind):
    site = getattr(obj, 'site', None)
    return {
        'title': obj.name,
        'subtitle': _('Tunnel endpoint outside this drawing'),
        'status': obj.get_status_display() if hasattr(obj, 'get_status_display') else None,
        'status_ok': getattr(obj, 'status', None) == 'active',
        'url': obj.get_absolute_url(),
        'fields': [
            {'label': _('Type'), 'value': _('Virtual machine') if kind == 'vm' else _('Device')},
            {'label': _('Role'), 'value': obj.role.name if getattr(obj, 'role', None) else None},
            {'label': _('Site'), 'value': site.name if site is not None else None,
             'url': site.get_absolute_url() if site is not None else None},
        ],
        'sections': [],
        'warnings': [],
    }


def tunnel_card(tunnel, terms):
    """Card for a tunnel: what it is, and every endpoint with its role,
    interface and outside IP."""
    rows = []
    for t in terms:
        _kind, obj = _owner(t.nl_iface)
        rows.append([
            t.get_role_display(),
            {'text': obj.name, 'url': obj.get_absolute_url()},
            {'text': t.nl_iface.name, 'url': t.nl_iface.get_absolute_url()},
            {'text': str(t.outside_ip.address), 'url': t.outside_ip.get_absolute_url()}
            if t.outside_ip_id else '—',
        ])
    profile = tunnel.ipsec_profile
    return {
        'title': tunnel.name,
        'subtitle': ' · '.join(x for x in [_('VPN tunnel'), _encapsulation(tunnel)] if x),
        'status': tunnel.get_status_display(),
        'status_ok': tunnel.status == 'active',
        'url': tunnel.get_absolute_url(),
        'fields': [
            {'label': _('Encapsulation'), 'value': _encapsulation(tunnel) or None},
            {'label': _('Group'), 'value': tunnel.group.name if tunnel.group_id else None},
            {'label': _('IPsec profile'), 'value': profile.name if profile else None,
             'url': profile.get_absolute_url() if profile else None},
            {'label': _('Tunnel ID'), 'value': tunnel.tunnel_id},
            {'label': _('Tenant'), 'value': tunnel.tenant.name if tunnel.tenant_id else None},
            {'label': _('Description'), 'value': tunnel.description or None},
        ],
        'sections': [{
            'title': _('Endpoints (%(n)d)') % {'n': len(rows)},
            'columns': [_('Role'), _('Device'), _('Interface'), _('Outside IP')],
            'widths': [13, 30, 21, 36],
            'rows': rows,
        }],
        'warnings': [],
    }
