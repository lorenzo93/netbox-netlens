import json

from django.contrib.auth.mixins import PermissionRequiredMixin
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.views import View

from dcim.forms.filtersets import DeviceFilterForm

from netbox_netlens.forms import OptionsForm
from netbox_netlens.graph import OPTION_PARAMS, RESERVED
from netbox_netlens.graph.options import resolve
from netbox_netlens.settings import get_setting


class TopologyView(PermissionRequiredMixin, View):
    permission_required = 'netbox_netlens.view_topology'

    def get(self, request):
        filter_form = DeviceFilterForm(request.GET)
        options = resolve(request.user, request.GET)
        options_form = OptionsForm(initial=options)
        config = {
            'api': {
                'graph': '/api/plugins/netlens/graph/',
                'layouts': '/api/plugins/netlens/layouts/',
                'preferences': '/api/plugins/netlens/preferences/',
            },
            'reserved': sorted(RESERVED),
            'option_params': list(OPTION_PARAMS),
            'warn_threshold': get_setting('warn_threshold'),
            'save_positions': bool(getattr(request.user, 'config', None) and
                                   request.user.config.get('plugins.netlens.save_positions')),
            'strings': {
                'empty_scope': _('Choose a site, role or other filter, then press Apply to draw the network.'),
                'confirm_large': _('This will draw {n} devices. Continue?'),
                'loading': _('Loading…'),
                'error': _('Failed to load the topology.'),
                'no_results': _('No devices match the current filters.'),
                'findings': _('Findings'),
                'export': _('Export'),
                'svg': _('SVG'), 'png': _('PNG'), 'pdf': _('PDF'),
                'fit': _('Fit'),
                'save_positions': _('Save positions'),
                'physical': _('Physical'), 'logical': _('Logical'),
                'all_vlans': _('All VLANs'),
                'vlan': _('VLAN'), 'iface_names': _('Interface names'),
                'ips': _('IP addresses'),
                'open_in_netbox': _('Open in NetBox'),
                'open_filters': _('Open filters'),
                'cancelled': _('Drawing cancelled. Narrow the filters and apply again.'),
                'expand_group': _('click to expand'),
                'findings_hint': _('Click a finding to show it on the drawing.'),
                'not_drawn': _('That object is not part of the drawing.'),
                'not_found': _('No device with that name in the drawing.'),
                'untagged_here': _('untagged ports in this VLAN'),
                'no_ips': _('No device in this drawing has an IP address in NetBox.'),
                'positions_saved': _('Positions will be saved for your user.'),
                'defaults_saved': _('Display options saved as your defaults.'),
                'save_failed': _('Could not save. Check your permissions.'),
            },
        }
        return render(request, 'netbox_netlens/topology.html', {
            'filter_form': filter_form,
            'options_form': options_form,
            'config': config,
        })