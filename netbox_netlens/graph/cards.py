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


def device_card(device, interfaces=None, ip_addresses=None, warnings=None):
    """§7.1 device card. `interfaces`/`ip_addresses` optional lists to summarize."""
    fields = [
        {'label': _('Status'), 'value': device.get_status_display()},
        {'label': _('Role'), 'value': device.role.name if device.role else None},
        {'label': _('Site'), 'value': device.site.name if device.site else None},
        {'label': _('Tenant'), 'value': device.tenant.name if device.tenant else None},
    ]
    primary = device.primary_ip4 or device.primary_ip6
    if primary:
        fields.append({'label': _('Primary IP'), 'value': str(primary.address)})
    if device.serial:
        fields.append({'label': _('Serial'), 'value': device.serial})
    sections = []
    warnings = list(warnings or [])
    if interfaces:
        rows = []
        for iface in interfaces:
            row = [
                {'text': iface.name, 'url': iface.get_absolute_url()},
                fmt_speed(parse_speed(iface)) or '—',
                iface.get_mode_display() or '—',
                '—',
                '—',
            ]
            rows.append(row)
        sections.append({'title': _('Interfaces'), 'columns': [_('Interface'), _('Speed'), _('Mode'), _('VLANs'), _('Peer')], 'rows': rows})
    return {
        'title': device.name,
        'subtitle': _('Device'),
        'url': device.get_absolute_url(),
        'fields': fields,
        'sections': sections,
        'warnings': warnings,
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
        label = obj.get_absolute_url() and str(obj)
        ends.append({'text': f"{term.cable_end}: {obj}", 'url': obj.get_absolute_url()})
    return {
        'title': _('Cable {id}').format(id=cable.pk),
        'subtitle': _('Cable'),
        'url': cable.get_absolute_url(),
        'fields': [
            {'label': _('Status'), 'value': cable.get_status_display()},
        ],
        'sections': [{'title': _('Terminations'), 'columns': [_('End'), _('Object')], 'rows': [[{'text': t['text'], 'url': t['url']}, {'text': t['text'], 'url': t['url']}] for t in ends]}],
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