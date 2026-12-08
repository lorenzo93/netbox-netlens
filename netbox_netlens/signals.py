from django.core.cache import cache
from django.db.models.signals import m2m_changed, post_delete, post_save
from django.dispatch import receiver


@receiver([post_save, post_delete])
def invalidate_cache(sender, **kwargs):
    try:
        cache.incr('netlens:gen')
    except ValueError:
        cache.set('netlens:gen', 2)