"""VLAN membership and carried-VLAN logic (IMPLEMENTATION.md §5)."""

ALL = 'ALL'  # sentinel: "every VLAN"


def effective_interface(iface):
    """LAG members usually carry no VLAN config themselves; use the LAG's."""
    if iface.lag_id and not iface.mode:
        return iface.lag
    return iface


def allowed(iface):
    """Return (set_of_vlan_pks | ALL, has_mode)."""
    i = effective_interface(iface)
    mode = i.mode
    if mode == 'access':
        return ({i.untagged_vlan_id} - {None}, True)
    if mode == 'tagged':
        tagged = {v.pk for v in i.tagged_vlans.all()}
        return ({i.untagged_vlan_id} - {None} | tagged, True)
    if mode == 'tagged-all':
        return (ALL, True)
    if mode == 'q-in-q':
        return ({i.qinq_svlan_id} - {None}, True)
    return (set(), False)


def expand(vlans, device_vlans):
    """Resolve the ALL sentinel to the VLANs seen on that device."""
    if vlans == ALL:
        return set(device_vlans)
    return set(vlans)


def carried(a, b, device_vlans_a, device_vlans_b):
    """VLAN IDs carried on the cable between interfaces a and b."""
    sa, ma = allowed(a)
    sb, mb = allowed(b)
    if not ma and not mb:
        return set()
    if not ma:
        return expand(sb, device_vlans_b)
    if not mb:
        return expand(sa, device_vlans_a)
    return expand(sa, device_vlans_a) & expand(sb, device_vlans_b)