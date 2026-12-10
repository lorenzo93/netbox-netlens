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
    count_only = str(query_dict.get('count_only', '')).lower() in ('1', 'true', 'yes', 'on')

    options = resolve(request_user, query_dict)

    if count_only:
        # The pre-flight size check only needs the number of devices in scope:
        # count them instead of building (and loading) the whole graph.
        from netbox_netlens.graph.scope import scope_devices
        return {
            'device_count': scope_devices(request_user, query_dict, options).count(),
            'warn_threshold': get_setting('warn_threshold'),
        }

    key = f"netlens:{_gen()}:{request_user.pk}:{hashlib.sha1(canonical_query(query_dict).encode()).hexdigest()}"
    try:
        cached = cache.get(key)
    except Exception:
        cached = None
    if cached is None:
        cached = _build(request_user, query_dict, view, options)
        try:
            cache.set(key, cached, 300)
        except Exception:
            pass
    # Saved positions and the save toggle change without touching the graph
    # data, so they are never cached with it: a reset or a fresh save must
    # show up on the very next load.
    result = dict(cached)
    result['positions'] = _saved_positions(request_user, view)
    result['settings'] = {
        'warn_threshold': get_setting('warn_threshold'),
        'save_positions': _save_positions(request_user),
    }
    return result


def _build(request_user, query_dict, view, options):
    data = load(request_user, query_dict, view=view, options=options)
    if view == 'logical':
        from netbox_netlens.graph.logical import build_logical
        result = build_logical(data)
    else:
        from netbox_netlens.graph.physical import build_physical
        result = build_physical(data)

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