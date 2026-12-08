from django.contrib.auth.mixins import PermissionRequiredMixin
from django.shortcuts import render
from django.views import View


class TopologyView(PermissionRequiredMixin, View):
    permission_required = 'netbox_netlens.view_topology'

    def get(self, request):
        return render(request, 'netbox_netlens/topology.html', {})