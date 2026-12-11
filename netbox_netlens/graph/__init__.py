"""Graph builder package."""

# Reserved query parameters of the graph API (IMPLEMENTATION.md §4.1)
RESERVED = {
    'view', 'count_only', 'show_end_devices', 'show_vms', 'show_planned',
    'show_patch_panels', 'show_circuits', 'show_power', 'show_wireless',
    'show_unconnected', 'show_neighbors', 'group_locations', 'group_vc',
    'ignore_types',
}

OPTION_PARAMS = [
    'show_end_devices', 'show_vms', 'show_planned', 'show_patch_panels',
    'show_circuits', 'show_power', 'show_wireless', 'show_unconnected',
    'show_neighbors', 'group_locations', 'group_vc', 'ignore_types',
]

# Tier ids: 0 core, 1 distribution, 2 access, 3 end
BUILTIN_TIERS = {
    'core': 0, 'core-switch': 0, 'router': 0, 'firewall': 0,
    'border-router': 0, 'spine': 0,
    'distribution': 1, 'distribution-switch': 1, 'aggregation': 1, 'leaf': 1,
    'access': 2, 'access-switch': 2, 'switch': 2, 'poe-switch': 2,
}

TIER_NAMES = {0: 'core', 1: 'distribution', 2: 'access', 3: 'end'}

BUILTIN_ICONS = {
    'router': 'router', 'border-router': 'router',
    'firewall': 'firewall',
    'core': 'switch', 'core-switch': 'switch', 'spine': 'switch',
    'distribution': 'switch', 'distribution-switch': 'switch',
    'aggregation': 'switch', 'leaf': 'switch',
    'access': 'switch', 'access-switch': 'switch', 'switch': 'switch', 'poe-switch': 'switch',
    'server': 'server', 'hypervisor': 'server', 'host': 'server',
    'access-point': 'access-point', 'ap': 'access-point', 'wireless-ap': 'access-point',
    'camera': 'camera', 'cctv': 'camera',
    'phone': 'phone', 'voip-phone': 'phone',
    'printer': 'printer',
    'storage': 'storage', 'nas': 'storage', 'san': 'storage',
    'pdu': 'pdu',
    'patch-panel': 'patch-panel',
    'console-server': 'console',
}

VLAN_PALETTE = [
    '#e6194b', '#3cb44b', '#4363d8', '#f58231', '#911eb4', '#42d4f4',
    '#f032e6', '#bfef45', '#469990', '#9a6324', '#800000', '#000075',
]

TIER_COLORS = {0: '#6366f1', 1: '#0ea5e9', 2: '#10b981', 3: '#64748b'}
