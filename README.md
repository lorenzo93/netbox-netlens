# NetLens

Automatic layer 2 network diagrams from NetBox data.

NetLens draws the topology of your NetBox instance as an interactive diagram: a
**physical view** (devices as nodes, cables as lines, with LAG collapse, VLAN
chips and grouping of end devices) and a **logical view** (VLAN bars with
membership dots, prefix bars, IP-to-VLAN mapping). Both views include
consistency checks (VLAN/speed/MTU mismatches, duplicate IPs, orphan VLANs),
detail cards, zoom/pan/drag, saved positions and SVG/PNG/PDF export.

![Physical view](docs/img/physical-light.png)
![Logical view](docs/img/logical-light.png)

Dark themes are supported (NetBox's theme toggle applies):

![Physical view, dark](docs/img/physical-dark.png)
![Logical view, dark](docs/img/logical-dark.png)

## Requirements

- NetBox 4.7 or later
- Python 3.12+

## Installation

1. Install the package into your NetBox virtual environment:

   ```bash
   /opt/netbox/venv/bin/pip install netbox-netlens
   ```

2. Add the plugin to `configuration.py`:

   ```python
   PLUGINS = ['netbox_netlens']

   # Optional settings (all optional; these are the defaults):
   PLUGINS_CONFIG = {
       'netbox_netlens': {
           # Map device role slugs to tiers: 0 core, 1 distribution, 2 access, 3 end.
           # Merged over the built-in mapping (core/core-switch/router/firewall/...
           # -> 0, distribution/... -> 1, access/... -> 2, everything else -> 3).
           'role_tiers': {'my-custom-role': 1},

           # Map device role slugs to icon names (router, firewall, switch,
           # server, access-point, camera, phone, printer, storage, pdu,
           # patch-panel, console, generic). Merged over the built-in mapping.
           'role_icons': {'my-custom-role': 'server'},

           # Override VLAN bar colors by VID (keys are VID strings):
           'vlan_colors': {'10': '#ff0000'},

           # Override line widths by speed (keys are kbps strings; 3 = thick):
           'speed_widths': {'10000000': 3},

           # A group of end devices collapses into one node when it has more
           # members than this:
           'group_threshold': 8,

           # Ask for confirmation before drawing more than this many devices:
           'warn_threshold': 200,

           # Restrict which consistency checks run (None = all). Check ids:
           # vlan_mismatch, native_vlan_mismatch, speed_mismatch, mtu_mismatch,
           # disabled_interface, orphan_vlan, vlan_without_prefix,
           # ip_outside_prefix, duplicate_ip, unconnected_device, planned_object
           'checks': None,
       },
   }
   ```

3. Run the migrations and collect the static files:

   ```bash
   /opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py migrate
   /opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py collectstatic --no-input
   ```

4. Restart NetBox (gunicorn/systemd) and grant users the permission
   **NetLens | Saved layout | Can view NetLens topology** (a superuser has it;
   for other users create an object permission or add the permission to a
   group).

5. Open **Plugins → NetLens** in NetBox, or go to
   `/plugins/netlens/?site=<site-slug>`.

## Usage

- The filter panel on the left filters devices exactly like NetBox's device
  list (site, role, status, tags, ...). The **Display options** fieldset
  toggles end devices, VMs, planned devices, patch panels, circuits, power,
  wireless, unconnected devices, neighbors, location grouping and VCs.
- The toolbar switches between the physical and logical view, shows VLAN chips
  (click to highlight a VLAN), toggles interface names and IP addresses, and
  exports SVG/PNG/PDF. **Fit** resets the zoom.
- Drag nodes to rearrange; enable **Save positions** to persist them per user
  and view. **Reset positions** clears the saved layout.
- **Save as my defaults** stores the current display options as your defaults.
- The findings button lists all consistency-check findings.

### API

`GET /api/plugins/netlens/graph/` returns the diagram as JSON. Reserved
parameters: `view` (`physical`|`logical`), `count_only`, and the display
options (`show_end_devices`, `show_vms`, `show_planned`, `show_patch_panels`,
`show_circuits`, `show_power`, `show_wireless`, `show_unconnected`,
`show_neighbors`, `group_locations`, `group_vc`, `ignore_types`). All other
parameters are NetBox device filters.

`GET/PUT /api/plugins/netlens/layouts/<view>/` and
`GET/PUT /api/plugins/netlens/preferences/` manage saved layouts and the
user's default options.

## License

Apache-2.0. See LICENSE.