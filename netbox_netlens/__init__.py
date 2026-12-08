from netbox.plugins import PluginConfig


class NetLensConfig(PluginConfig):
    name = 'netbox_netlens'
    verbose_name = 'NetLens'
    description = 'Automatic layer 2 network diagrams'
    version = '0.1.0'
    author = 'NetLens contributors'
    base_url = 'netlens'
    min_version = '4.7.0'
    default_settings = {}          # real defaults live in settings.py (dict merging)

    def ready(self):
        super().ready()
        from . import signals  # noqa: F401


config = NetLensConfig