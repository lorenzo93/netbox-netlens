# NetLens

Automatic layer 2 network diagrams from NetBox data.

NetLens draws the topology of your NetBox instance as an interactive diagram:
devices as tiered boxes, cables as links (with LAG collapse, interface names
and grouping of end devices), VPN tunnels, virtual machines under their host, VLAN chips that highlight where each VLAN is
carried, consistency checks (VLAN/speed/MTU mismatches, duplicate IPs, orphan
VLANs), detail cards, zoom/pan/drag, saved positions and SVG/PNG/PDF export.
The graph API also offers a logical (VLAN/prefix) view as JSON.

![Physical view](docs/img/physical-light.png)

Click a device or a link for its card: interfaces with speed, VLANs and peer;
both ends of a cable with their VLAN mode, what the link carries and why a
check fired.

![Device card](docs/img/card-light.png)

Dark themes are supported (NetBox's theme toggle applies):

![Physical view, dark](docs/img/physical-dark.png)
![Device card, dark](docs/img/card-dark.png)

## Requirements

- NetBox 4.7 or later
- Python 3.12+

## Installation

1. Install the package into your NetBox virtual environment:

   ```bash
   /opt/netbox/venv/bin/pip install netbox-netlens==0.3.1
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

- Open **Plugins → NetLens**. The **Filters** tab filters devices exactly like
  NetBox's device list (site, role, status, tags, ...); its **Display options**
  toggle end devices, VMs, planned devices, patch panels, circuits, power,
  wireless, unconnected devices, neighbors, location grouping and VCs.
  **Apply** draws the result on the **Drawing** tab. A link that already
  carries a filter (e.g. `/plugins/netlens/?site=rome-dc`) opens straight on
  the drawing.
- The drawing is tiered: core/routers/firewalls on top, then distribution,
  access and end devices. Same-tier links are drawn as arcs when other boxes
  sit in between; parallel cables fan out; LAGs are one thick purple line.
- **VLAN chips** highlight the links and devices that carry a VLAN and dim the
  rest; the selection is kept in the URL (`vlan=vlan:<vid>`). With several
  sites in one drawing, each site's VLAN keeps its own chip; when two chips
  would read the same (same VID and name), every chip shows its site and a
  click selects that site's VLAN only (`vlan=vlan:<vid>@<site>`). Devices
  whose name another site also uses show their site under the name.
- **Interface names** shows the interface of each end next to that end;
  **IP addresses** adds each device's primary IP. Pills are hidden when you
  zoom out too far to read them.
- **VPN tunnels** (NetBox's VPN → Tunnels) are thin pink links in a soft halo, labelled
  with the tunnel name and protocol. A hub-and-spoke tunnel draws one link
  from the hub to each spoke. An endpoint that is not in the drawing (another
  site, a VM, a device filtered out) is a dashed box above the drawing with its
  site, so the far end of a site-to-site VPN is visible. The tunnel's card
  lists every endpoint with its role, interface and outside IP. The switch
  only appears when the drawing has tunnels.
- **VMs** draws the virtual machines in a row below the devices, each on a
  dashed line from its host (the VM's device; a VM with only a cluster hangs
  under the cluster's first drawn host). A host with more VMs than the group
  threshold gets one "9 VMs" box; the VMs of a host inside a collapsed group
  hang under the group. Off by default; the switch only appears when VMs run
  on a drawn device.
- Click a device, link, pill or "!" badge for its detail card (interfaces with
  VLANs and peers, IPs, both ends of a link with their VLAN mode, carried
  VLANs, plain-language warnings). <kbd>Esc</kbd> closes it.
- Click a collapsed group ("12 servers") to expand it; **Collapse groups**
  folds them again.
- Drag boxes to arrange them; positions are kept while you change VLANs,
  toggles or groups. **Layout → Save positions** stores them for your user;
  **Reset positions** returns to the automatic layout.
- Zoom with the wheel/pinch or the **+ / −** buttons; the fit button shows the
  whole drawing. **Export** saves SVG, PNG or PDF of the whole drawing.
- **Findings** lists every consistency-check finding; click one to jump to
  the object.
- **Save as my defaults** (Filters tab) stores the display options as your
  defaults.

To try it with sample data on a development instance:

```bash
python manage.py netlens_load_sample --campus
```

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

## Development

Every build step is a `make` target, the same on your machine and in CI
(`make help` lists them):

```bash
make tools          # pinned lint/build/publish tools (dev/requirements/tools.txt)
make lint           # ruff + JS syntax check
make build          # wheel + sdist in dist/, verified, with SHA256SUMS
make netbox         # clone NetBox into .ci/netbox, install it with the plugin, migrate
make test           # unit tests
make browser-deps sample serve test-browser   # browser tests (Playwright)
```

`make netbox` needs PostgreSQL and Redis; see `dev/ci/setup-netbox.sh` for
the settings (`NETBOX_VERSION`, `NETBOX_DIR`, `DB_*`, `REDIS_HOST`). Tool
versions are pinned with hashes in `dev/requirements/*.txt`; change the
`.in` files and run `make requirements` to update them.

### Branches and CI

- Work on a short-lived branch and open a pull request into `development`.
- CI (`.github/workflows/ci.yml`) validates pull requests that touch the
  plugin, its packaging or the pipeline: lint first, then the package build,
  unit tests on NetBox 4.7.0 and 4.7.7, and the browser tests.
- `main` is the release branch: only release pull requests from
  `development` are merged into it, and only `main` publishes.

## Releasing

1. On `development`, bump `__version__` in `netbox_netlens/__init__.py`
   (SemVer; this is the only place the version is set).
2. Open a pull request from `development` into `main` titled exactly
   `Release vX.Y.Z`. The release checks fail unless the version is new, the
   title matches and the source is `development`.
3. Merge it. `.github/workflows/release.yml` then runs CI again, publishes
   the wheel and sdist to PyPI, creates the tag `vX.Y.Z` and a GitHub Release
   with the same files, `SHA256SUMS` and generated notes. Nobody tags by
   hand; if any step fails, no tag or release is created.

One-time setup on GitHub and PyPI:

- PyPI: add a trusted publisher for this repository (workflow `release.yml`,
  environment `pypi`). No API token is stored.
- GitHub: create the `pypi` environment and limit it to the `main` branch;
  protect `main` and `development` (pull requests only, required checks:
  CI, and "Release checks" on `main`).

## License

Apache-2.0. See LICENSE.