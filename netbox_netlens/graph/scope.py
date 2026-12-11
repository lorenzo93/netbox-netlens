"""Filtering: query params -> the device queryset in scope (IMPLEMENTATION.md §4.2)."""
from django.core.exceptions import ValidationError

from dcim.choices import DeviceStatusChoices
from dcim.filtersets import DeviceFilterSet
from dcim.models import Device

from netbox_netlens.graph import RESERVED


class EmptyScope(Exception):
    """The request carried no device-filter params (§4.2 empty-scope rule)."""


def strip_reserved(query_dict):
    """Copy of the query dict without the reserved NetLens params."""
    qd = query_dict.copy()
    for key in RESERVED:
        qd.pop(key, None)
    return qd


def is_empty_scope(query_dict):
    return not strip_reserved(query_dict)


def scope_devices(user, query_dict, options=None):
    """Return the restricted device queryset for the user's filters.

    Applies, in order: the device filter params, planned exclusion, end-device
    exclusion, and the one-hop neighbor expansion.
    """
    qd = strip_reserved(query_dict)
    base = Device.objects.restrict(user, 'view')
    fs = DeviceFilterSet(qd, queryset=base)
    if not fs.is_valid():
        raise ValidationError(fs.errors)
    qs = fs.qs

    if options is not None:
        if not options.get('show_planned'):
            qs = qs.exclude(status=DeviceStatusChoices.STATUS_PLANNED)
        if options.get('show_neighbors'):
            qs = _with_neighbors(user, qs)
    return qs


def _with_neighbors(user, qs):
    """Add devices one cable-hop away from any scoped device's interface."""
    from dcim.models import CableTermination, Interface
    from django.contrib.contenttypes.models import ContentType

    iface_ct = ContentType.objects.get_for_model(Interface)
    device_ids = list(qs.values_list('id', flat=True)[:500])
    if not device_ids:
        return qs
    # Cables on the scoped devices' interfaces (termination ids are interface
    # ids, not device ids).
    cable_ids = list(
        CableTermination.objects.filter(
            termination_type=iface_ct,
            termination_id__in=Interface.objects.filter(device_id__in=device_ids).values('id'),
        ).values_list('cable_id', flat=True)[:5000]
    )
    if not cable_ids:
        return qs
    neighbor_iface_ids = set(
        CableTermination.objects.filter(
            cable_id__in=cable_ids,
            termination_type=iface_ct,
        ).values_list('termination_id', flat=True)
    )
    if not neighbor_iface_ids:
        return qs
    neighbor_ids = set(
        Interface.objects.filter(
            id__in=neighbor_iface_ids,
        ).values_list('device_id', flat=True)
    ) - set(device_ids)
    if not neighbor_ids:
        return qs
    base = Device.objects.restrict(user, 'view')
    return qs | base.filter(id__in=neighbor_ids)


def drop_end_devices(devices, options):
    """Exclude tier-3 devices from an iterable of devices when show_end_devices is off."""
    from netbox_netlens.graph.options import is_switch, tier_for

    if options.get('show_end_devices', True):
        return list(devices)
    return [d for d in devices if is_switch(tier_for(d))]
