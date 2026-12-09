"""Resolve display options: URL param → user's saved defaults → plugin defaults.

The option keys are the ones in `netbox_netlens.graph.OPTION_PARAMS`. The user's
saved defaults live in their `UserConfig` under `plugins.netlens.options` (a dict).
"""
from netbox_netlens.graph import BUILTIN_ICONS, BUILTIN_TIERS, TIER_COLORS, TIER_NAMES
from netbox_netlens.settings import get_setting

# Per §4.1 of the implementation guide: everything is on by default except
# planned/patch panels/circuits/power/wireless/unconnected/neighbors and the
# two grouping switches.
OPTION_DEFAULTS = {
    'show_end_devices': True,
    'show_vms': True,
    'show_planned': False,
    'show_patch_panels': False,
    'show_circuits': False,
    'show_power': False,
    'show_wireless': False,
    'show_unconnected': False,
    'show_neighbors': False,
    'group_locations': False,
    'group_vc': False,
}

# Values of the `ignore_types` repeatable param.
IGNORE_TYPES = {
    'consoleport', 'consoleserverport', 'powerport', 'poweroutlet',
    'frontport', 'rearport', 'circuittermination', 'powerfeed', 'interface',
}


def _as_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).lower() in ('1', 'true', 'on', 'yes')


def user_defaults(user):
    """The user's saved option dict, or {} for anonymous users."""
    if user is None or not getattr(user, 'is_authenticated', False):
        return {}
    cfg = getattr(user, 'config', None)
    if cfg is None:
        return {}
    try:
        data = cfg.get('plugins.netlens.options')
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def resolve(user, query_dict):
    """Return the effective options dict for this request."""
    saved = user_defaults(user)
    options = dict(OPTION_DEFAULTS)
    # saved defaults next, then URL params on top (highest precedence)
    for key in OPTION_DEFAULTS:
        if key in saved:
            options[key] = _as_bool(saved[key], options[key])
        if query_dict and key in query_dict:
            options[key] = _as_bool(query_dict[key], options[key])
    # ignore_types: repeatable URL param only
    if query_dict:
        ignored = query_dict.getlist('ignore_types') if hasattr(query_dict, 'getlist') else []
        options['ignore_types'] = [t for t in ignored if t in IGNORE_TYPES]
    else:
        options['ignore_types'] = []
    return options


def tier_for(device, role_tiers=None, tiers=None):
    """Tier id (0..3) of a device: role tier override, builtin, else end (3)."""
    role_tiers = role_tiers if role_tiers is not None else get_setting('role_tiers')
    builtin = tiers if tiers is not None else BUILTIN_TIERS
    role = getattr(device, 'role', None)
    if role is not None:
        if role.slug in role_tiers:
            return int(role_tiers[role.slug])
        if role.slug in builtin:
            return builtin[role.slug]
    return 3


def icon_for(role_slug, icon_overrides=None):
    """Icon name for a role slug: user overrides first, builtin, else 'generic'."""
    overrides = icon_overrides if icon_overrides is not None else get_setting('role_icons')
    if role_slug in overrides:
        return overrides[role_slug]
    if role_slug in BUILTIN_ICONS:
        return BUILTIN_ICONS[role_slug]
    return 'generic'


def is_switch(tier):
    return tier in (0, 1, 2)


def speed_widths():
    """Effective (limit, width) table from the `speed_widths` setting."""
    from netbox_netlens.graph.speed import BUILTIN_WIDTHS
    overrides = get_setting('speed_widths') or {}
    if not overrides:
        return BUILTIN_WIDTHS
    table = {}
    for limit, width in BUILTIN_WIDTHS:
        table[limit] = width
    for key, width in overrides.items():
        try:
            table[float(key)] = width
        except (TypeError, ValueError):
            continue
    return sorted(table.items())


def checks_enabled():
    """Set of enabled check ids, or None meaning "all"."""
    setting = get_setting('checks')
    if setting is None:
        return None
    return set(setting)