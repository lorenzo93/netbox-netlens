from netbox.plugins import PluginConfig

# The one place the version lives: pyproject.toml reads it from here, and
# the release workflow checks that the pushed tag (vX.Y.Z) matches it.
__version__ = '0.3.0'


class NetLensConfig(PluginConfig):
    name = 'netbox_netlens'
    verbose_name = 'NetLens'
    description = 'Automatic layer 2 network diagrams'
    version = __version__
    author = 'NetLens contributors'
    base_url = 'netlens'
    min_version = '4.7.0'
    default_settings = {}          # real defaults live in settings.py (dict merging)

    def ready(self):
        super().ready()
        from . import signals  # noqa: F401


config = NetLensConfig
