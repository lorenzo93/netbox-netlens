from django.conf import settings as dj

DEFAULTS = {
    'role_icons': {},     # user overrides merged over BUILTIN_ICONS
    'role_tiers': {},     # user overrides merged over BUILTIN_TIERS
    'vlan_colors': {},    # {"10": "#ff0000"} keys are VID strings
    'speed_widths': {},   # {"10000000": 3} keys = kbps strings; merged over BUILTIN_WIDTHS
    'group_threshold': 8,
    'warn_threshold': 200,
    'checks': None,       # None = all; else list of check ids
}


def get_setting(name):
    user = dj.PLUGINS_CONFIG.get('netbox_netlens', {})
    return user.get(name, DEFAULTS[name])
