from django.core.cache import cache
from django.db.models.signals import m2m_changed, post_delete, post_save
from django.dispatch import receiver

# Apps whose objects feed the graph (devices, cables, VLANs, IPs, VMs,
# circuits, wireless, VPN tunnels, tenants, tags/custom fields) plus users (saved default
# options live in UserConfig). Saves elsewhere — sessions, change logging,
# NetLens' own saved layouts (positions are never cached) — leave the cached
# graphs alone.
GRAPH_APPS = {'dcim', 'ipam', 'virtualization', 'circuits', 'wireless', 'vpn', 'tenancy', 'extras', 'users'}


def _bump():
    try:
        cache.incr('netlens:gen')
    except ValueError:
        cache.set('netlens:gen', 2)


@receiver([post_save, post_delete])
def invalidate_cache(sender, **kwargs):
    if getattr(getattr(sender, '_meta', None), 'app_label', None) in GRAPH_APPS:
        _bump()


@receiver(m2m_changed)
def invalidate_cache_m2m(sender, action=None, instance=None, **kwargs):
    # e.g. Interface.tagged_vlans: the VLANs a link carries change without
    # any post_save on the interface.
    if action not in ('post_add', 'post_remove', 'post_clear'):
        return
    if getattr(getattr(instance, '_meta', None), 'app_label', None) in GRAPH_APPS:
        _bump()
