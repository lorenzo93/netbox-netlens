"""VLAN palette (IMPLEMENTATION.md §9.3)."""
from netbox_netlens.graph import VLAN_PALETTE
from netbox_netlens.settings import get_setting


def vlan_color(vid):
    """Deterministic color for a VID; overridable via the `vlan_colors` setting."""
    overrides = get_setting('vlan_colors') or {}
    key = str(vid)
    if key in overrides:
        return overrides[key]
    return VLAN_PALETTE[vid % len(VLAN_PALETTE)]
