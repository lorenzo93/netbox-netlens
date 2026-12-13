"""Detail cards (§7.1): the server builds them, JS renders them generically.

Every card is a dict: {title, subtitle, url, fields, sections, warnings}.
A field/row cell is a string or {"text": ..., "url": ...}.
"""
from django.utils.translation import gettext as _

from netbox_netlens.graph.speed import parse_speed


def fmt_speed(kbps):
    if kbps is None:
        return None
    if kbps >= 1000000:
        value = kbps / 1000000
        return f"{value:g}G"
    value = kbps / 1000
    return f"{value:g}M"


def fmt_ips(ips):
    return [str(ip.address) for ip in ips]


def _vlan_vid(vlan):
    return getattr(vlan, 'vid', None)


def side_vlans(iface):
    """Describe the VLAN config of one interface (LAG members use their LAG's).

    Returns (mode, vids, native) where mode is one of 'access', 'tagged',
    'tagged-all', 'q-in-q' or None, vids is a sorted list of VIDs (or the
    string 'all') and native is the untagged VID or None.
    """
    from netbox_netlens.graph.vlans import effective_interface
    if iface is None or not hasattr(iface, 'mode'):
        return None, [], None
    eff = effective_interface(iface)
    mode = eff.mode or None
    native = _vlan_vid(eff.untagged_vlan) if eff.untagged_vlan_id else None
    if mode == 'access':
        return mode, ([native] if native is not None else []), native
    if mode == 'tagged':
        vids = {_vlan_vid(v) for v in eff.tagged_vlans.all()}
        if native is not None:
            vids.add(native)
        return mode, sorted(v for v in vids if v is not None), native
    if mode == 'tagged-all':
        return mode, 'all', native
    if mode == 'q-in-q':
        svlan = _vlan_vid(eff.qinq_svlan) if getattr(eff, 'qinq_svlan_id', None) else None
        return mode, ([svlan] if svlan is not None else []), native
    return None, [], None


def vlan_text(iface):
    """Short VLAN summary of one interface: "10", "10, 20", "all" or "—"."""
    _mode, vids, _native = side_vlans(iface)
    if vids == 'all':
        return _('all')
    return ', '.join(str(v) for v in vids) or '—'


def mode_text(iface):
    """Human mode description of one side of a link (prototype "A mode")."""
    mode, vids, native = side_vlans(iface)
    if mode == 'access':
        return _('Access · untagged %(vid)s') % {'vid': native if native is not None else '—'}
    if mode == 'tagged':
        text = _('Tagged · %(vids)s') % {'vids': ', '.join(str(v) for v in vids) or '—'}
        if native is not None:
            text += ' ' + _('(native %(vid)s)') % {'vid': native}
        return text
    if mode == 'tagged-all':
        return _('Tagged · all VLANs')
    if mode == 'q-in-q':
        return _('Q-in-Q · S-VLAN %(vid)s') % {'vid': ', '.join(str(v) for v in vids) or '—'}
    return _('Host port (no VLAN mode)')


def _peer_text(iface, endpoints=None):
    """"device iface" of the far end(s) of an interface's cable path, or None."""
    if endpoints is not None:
        ends = endpoints.get(iface.pk) or []
    else:
        try:
            path = iface.path
            if path is None or not path.is_complete:
                return None
            ends = iface.connected_endpoints or []
        except Exception:
            return None
    names = []
    for end in ends:
        dev = getattr(end, 'device', None) or getattr(end, 'virtual_machine', None)
        names.append(f"{dev.name} {end.name}" if dev is not None else str(end))
    return ', '.join(names) or None


def device_card(device, interfaces=None, ip_addresses=None, warnings=None, endpoints=None):
    """§7.1 device card (prototype devPop): key facts, connected interfaces
    with speed/VLANs/peer, and the device's IP addresses."""
    rack = None
    if device.rack_id and device.rack:
        rack = device.rack.name
        if device.position is not None:
            rack = f"{rack} · U{device.position:g}"
    dtype = None
    if device.device_type_id and device.device_type:
        dtype = str(device.device_type)
    primary = device.primary_ip4 or device.primary_ip6
    platform = getattr(device, 'platform', None)
    fields = [
        {'label': _('Role'), 'value': device.role.name if device.role else None},
        {'label': _('Type'), 'value': dtype},
        {'label': _('Platform'), 'value': platform.name if platform else None},
        {'label': _('Site'), 'value': device.site.name if device.site else None},
        {'label': _('Location'), 'value': device.location.name if device.location_id and device.location else None},
        {'label': _('Rack / U'), 'value': rack},
        {'label': _('Serial'), 'value': device.serial or None},
        {'label': _('Primary IP'), 'value': str(primary.address) if primary else None},
        {'label': _('Tenant'), 'value': device.tenant.name if device.tenant else None},
    ]
    sections = []
    interfaces = list(interfaces or [])
    connected = []
    for iface in interfaces:
        peer = _peer_text(iface, endpoints)
        if peer is None:
            continue
        connected.append([
            {'text': iface.name, 'url': iface.get_absolute_url()},
            fmt_speed(parse_speed(iface)) or '—',
            vlan_text(iface),
            peer,
        ])
    if interfaces:
        sections.append({
            'title': _('Interfaces (%(n)d connected)') % {'n': len(connected)},
            'columns': [_('Interface'), _('Speed'), _('VLANs'), _('Peer')],
            'widths': [25, 15, 22, 38],
            'rows': connected,
        })
    if ip_addresses:
        iface_names = {i.pk: i.name for i in interfaces}
        rows = []
        for ip in sorted(ip_addresses, key=lambda a: (iface_names.get(a.assigned_object_id, ''), str(a.address))):
            rows.append([iface_names.get(ip.assigned_object_id, '—'),
                         {'text': str(ip.address), 'url': ip.get_absolute_url()}])
        sections.append({'title': _('IP addresses'), 'columns': None, 'widths': [34, 66],
                         'rows': rows, 'mono': True})
    return {
        'title': device.name,
        'subtitle': ' · '.join(x for x in [device.role.name if device.role else None, dtype] if x) or _('Device'),
        'status': device.get_status_display(),
        'status_ok': device.status == 'active',
        'url': device.get_absolute_url(),
        'fields': fields,
        'sections': sections,
        'warnings': list(warnings or []),
    }


def link_card(line, a, b, cables=None, members=None, messages=None):
    """Card for a physical link (cable, multi-cable path or collapsed LAG):
    the prototype's linkPop — sides, modes, carried VLANs, plain-language
    warnings."""
    cables = list(cables or [])
    kind = line.get('kind')
    a_dev = getattr(getattr(a, 'device', None), 'name', '') if a is not None else ''
    b_dev = getattr(getattr(b, 'device', None), 'name', '') if b is not None else ''
    if kind == 'lag':
        title = _('LAG %(a)s ↔ %(b)s') % {'a': line.get('source_label'), 'b': line.get('target_label')}
    elif len(cables) == 1:
        title = _('Cable %(label)s') % {'label': cables[0].label or f'#{cables[0].pk}'}
    else:
        title = _('Path %(a)s ↔ %(b)s') % {'a': a_dev, 'b': b_dev}
    sub = []
    if len(cables) == 1:
        c = cables[0]
        if c.type:
            sub.append(c.get_type_display())
        if c.length is not None:
            sub.append(f"{c.length:g} {c.get_length_unit_display() or ''}".strip())
        if c.color:
            sub.append('#' + c.color)
    elif cables:
        sub.append(_('%(n)d cables') % {'n': len(cables)})
    status = None
    if cables:
        planned = any(c.status == 'planned' for c in cables)
        status = _('Planned') if planned else cables[0].get_status_display()
    fields = [
        {'label': _('Speed'), 'value': fmt_speed(line.get('speed_kbps'))},
        {'label': _('A side'), 'value': f"{a_dev} {line.get('source_label') or ''}".strip(),
         'url': a.get_absolute_url() if a is not None and hasattr(a, 'get_absolute_url') else None},
        {'label': _('B side'), 'value': f"{b_dev} {line.get('target_label') or ''}".strip(),
         'url': b.get_absolute_url() if b is not None and hasattr(b, 'get_absolute_url') else None},
        {'label': _('A mode'), 'value': mode_text(a)},
        {'label': _('B mode'), 'value': mode_text(b)},
        {'label': _('Carries'), 'vlans': line.get('vlans') or [], 'value': None if line.get('vlans') else '—'},
    ]
    if members:
        fields.insert(1, {'label': _('Members'), 'value': ', '.join(members)})
    sections = []
    if len(cables) > 1:
        sections.append({'title': _('Cables'), 'columns': None, 'widths': [100],
                         'rows': [[{'text': c.label or f'#{c.pk}', 'url': c.get_absolute_url()}] for c in cables]})
    warnings = [{'check': check, 'message': (messages or {}).get(check, '')}
                for check in line.get('warnings') or []]
    if line.get('planned'):
        warnings.append({'check': 'planned_object', 'message': _('Planned link: not yet installed.')})
    return {
        'title': title,
        'subtitle': ' · '.join(sub) or (_('LAG') if kind == 'lag' else _('Link')),
        'status': status,
        'status_ok': status is not None and not line.get('planned') and cables and cables[0].status == 'connected',
        'url': cables[0].get_absolute_url() if len(cables) == 1 else None,
        'fields': fields,
        'sections': sections,
        'warnings': warnings,
    }


def group_card(group, nodes_by_id):
    rows = []
    for member in group.get('members', []):
        node = nodes_by_id.get(member)
        rows.append([node['label'] if node else member])
    return {
        'title': group['label'],
        'subtitle': _('Virtual machines on this host') if group.get('vms') else _('Group of end devices'),
        'url': None,
        'fields': [],
        'sections': [{'title': _('Members'), 'columns': None, 'widths': [100], 'rows': rows}],
        'warnings': [],
        'group': group['id'],
    }


def vm_card(vm):
    return {
        'title': vm.name,
        'subtitle': _('Virtual machine'),
        'url': vm.get_absolute_url(),
        'fields': [
            {'label': _('Status'), 'value': vm.get_status_display()},
            {'label': _('Cluster'), 'value': vm.cluster.name if vm.cluster else None},
            {'label': _('Role'), 'value': vm.role.name if getattr(vm, 'role', None) else None},
        ],
        'sections': [],
        'warnings': [],
    }


def cable_card(cable, warnings=None):
    ends = []
    for term in cable.terminations.all():
        obj = term.termination
        if obj is None:
            continue
        dev = getattr(obj, 'device', None)
        ends.append({'end': term.cable_end, 'text': f"{dev.name} {obj}" if dev is not None else str(obj),
                     'url': obj.get_absolute_url()})
    return {
        'title': _('Cable {id}').format(id=cable.pk),
        'subtitle': _('Cable'),
        'url': cable.get_absolute_url(),
        'fields': [
            {'label': _('Status'), 'value': cable.get_status_display()},
        ],
        'sections': [{
            'title': _('Terminations'),
            'columns': [_('End'), _('Object')],
            'rows': [[t['end'], {'text': t['text'], 'url': t['url']}] for t in ends],
        }],
        'warnings': list(warnings or []),
    }


def vlan_card(vlan, warnings=None):
    return {
        'title': _('VLAN {vid}').format(vid=vlan.vid),
        'subtitle': vlan.name or _('VLAN'),
        'url': vlan.get_absolute_url(),
        'fields': [
            {'label': _('VID'), 'value': vlan.vid},
            {'label': _('Group'), 'value': vlan.group.name if vlan.group else None},
            {'label': _('Tenant'), 'value': vlan.tenant.name if vlan.tenant else None},
        ],
        'sections': [],
        'warnings': list(warnings or []),
    }


def generic_card(obj, title=None, subtitle=None, warnings=None):
    return {
        'title': title or str(obj),
        'subtitle': subtitle or type(obj).__name__,
        'url': getattr(obj, 'get_absolute_url', lambda: None)(),
        'fields': [],
        'sections': [],
        'warnings': list(warnings or []),
    }
