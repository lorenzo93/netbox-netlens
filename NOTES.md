# Decisions taken during implementation

- NetBox 4.7.6 blocks `makemigrations` unless `configuration.DEVELOPER = True`; added that to the
  dev configuration (outside the repo, per §2).
- `manage.py migrate` on a fresh database takes longer than the tool's foreground timeout; run it
  in the background and wait for completion.
- Django Debug Toolbar check (debug_toolbar.E001) fails tests when DEBUG=False; added `DEBUG_TOOLBAR_CONFIG = {'IS_RUNNING_TESTS': False}` to `netbox/local_settings.py` in the dev NetBox clone (outside the repo).
