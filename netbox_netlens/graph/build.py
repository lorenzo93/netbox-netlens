"""Entry point: request params -> §7 response dict, cached per user (IMPLEMENTATION.md §8.6)."""
import hashlib
from urllib.parse import urlencode

from django.core.cache import cache
from django.utils.translation import gettext as _

from netbox_netlens.graph.load import load
from netbox_netlens.graph.options import resolve
from netbox_netlens.graph.scope import is_empty_scope
from netbox_netlens.settings import get_setting


def canonical_query(query_dict):
    """Sorted urlencode of all params except count_only, for the cache key."""
    items = []
    for key in sorted(query_dict.keys()):
        if key == 'count_only':
            continue
        for value in sorted(query_dict.getlist(key)):
            items.append((key, value))
    return urlencode(items)


def _gen():
    try:
        return cache.get_or_set('netlens:gen', 1)
    except Exception:
        return 1


def build_graph(request_user, query_dict):
    """Return the §7 response dict (or {'empty': True} for the empty-scope rule)."""
    if is_empty_scope(query_dict):
        return {'empty': True}

    view = query_dict.get('view', 'physical')
    if view not in ('physical', 'logical'):
        view = 'physical'
    count_only = query_dict.get('count_only', '').lower() in ('1', 'true', 'yes', 'on')

    options = resolve(request_user, query_dict)

    key = f"netlens:{_gen()}:{request_user.pk}:{hashlib.sha1(canonical_query(query_dict).encode()).hexdigest()}"
    try:
        cached = cache.get(key)
    except Exception:
        cached = None
    if cached is not None:
        return cached

    data = load(request_user, query_dict, view=view, options=options)
    if view == 'logical':
        from netbox_netlens.graph.logical import build_logical
        result = build_logical(data)
    else:
        from netbox_netlens.graph.physical import build_physical
        result = build_physical(data)

    if count_only:
        result = {
            'device_count': len(data.devices),
            'warn_threshold': get_setting('warn_threshold'),
        }
    else:
        result['positions'] = _saved_positions(request_user, view)
        result['settings'] = {
            'warn_threshold': get_setting('warn_threshold'),
            'save_positions': _save_positions(request_user),
        }

    try:
        cache.set(key, result, 300)
    except Exception:
        pass
    return result


def _saved_positions(request_user, view):
    from netbox_netlens.models import SavedLayout
    layout = SavedLayout.objects.filter(user=request_user, view=view).first()
    return layout.positions if layout else {}


def _save_positions(request_user):
    cfg = getattr(request_user, 'config', None)
    if cfg is None:
        return False
    try:
        return bool(cfg.get('plugins.netlens.save_positions'))
    except Exception:
        return False