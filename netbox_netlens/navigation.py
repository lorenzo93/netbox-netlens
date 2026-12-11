from netbox.plugins import PluginMenuItem

menu_items = (
    PluginMenuItem(
        link='plugins:netbox_netlens:topology',
        link_text='NetLens',
        permissions=['netbox_netlens.view_topology'],
    ),
)
