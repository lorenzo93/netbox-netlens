"""Turn a user query into the `Data` snapshot the builders consume.

Every queryset here is either permission-restricted via `.restrict(user, 'view')`
or derived from an already-restricted device set.
"""
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q

from dcim.models import Cable, CableTermination, Device, Interface
from ipam.models import IPAddress, Prefix, VLAN
from virtualization.models import VirtualMachine, VMInterface

from netbox_netlens.graph.loader import Data


def bool_param(query_dict, name, default=False):
    val = query_dict.get(name)
    if val is None:
        return default
    return val.lower() in ('1', 'true', 'yes', 'on')


def load(user, query_dict, view='physical', options=None):
    from .scope import drop_end_devices, scope_devices
    options = options or {}
    scoped = scope_devices(user, query_dict, options)

    data = Data(user=user, view=view, options=options)
    data.devices = drop_end_devices(
        Device.objects.filter(id__in=scoped.values('id'))
        .select_related('role', 'device_type__manufacturer', 'site', 'rack', 'location', 'platform',
                        'primary_ip4', 'primary_ip6', 'tenant'),
        options,
    )
    device_ids = set(d.pk for d in data.devices)

    # --- interfaces on physical devices -----------------------------------
    # `cable` and `_path` are FKs; select them so the builders never hit the
    # per-object refresh in Interface.path / CabledObjectModel.cable.
    data.interfaces = list(
        Interface.objects.filter(device_id__in=device_ids)
        .select_related('device', 'lag', 'untagged_vlan', '_path', 'cable')
        .prefetch_related('tagged_vlans')
    )

    # --- virtual machines and their interfaces (logical view) ----------------
    if view == 'logical':
        vms = list(VirtualMachine.objects.restrict(user, 'view').all())
        data.vms = vms
        vm_iface_qs = VMInterface.objects.filter(virtual_machine__in=[v.pk for v in vms])
        data.vm_interfaces = list(vm_iface_qs.select_related('virtual_machine')
                                  .prefetch_related('tagged_vlans'))
    elif options.get('show_vms'):
        _load_hosted_vms(data, user)

    # --- cables terminating on in-scope interfaces ---------------------------
    iface_ct = ContentType.objects.get_for_model(Interface)
    iface_ids = [i.pk for i in data.interfaces]
    if view == 'logical':
        data.interfaces += data.vm_interfaces
        iface_ids += [i.pk for i in data.vm_interfaces]
    cable_terminations = list(
        CableTermination.objects.filter(
            termination_type=iface_ct, termination_id__in=iface_ids,
        ).select_related('cable')
    )
    cable_ids = sorted({t.cable_id for t in cable_terminations if t.cable_id})
    data.cables = list(
        Cable.objects.restrict(user, 'view').filter(id__in=cable_ids)
        .prefetch_related('terminations')
    )

    # Pre-load the cable paths the builders touch so `iface.path` /
    # `iface.connected_endpoints` never fall back to a per-object refresh.
    # Cache them per interface the way Django's FK descriptors do: set the
    # related-object cache so `iface._path` resolves without a query.
    from dcim.models import CablePath
    path_ids = sorted({iface._path_id for iface in data.interfaces if iface._path_id})
    data.cable_paths = list(CablePath.objects.filter(id__in=path_ids))
    path_by_id = {cp.pk: cp for cp in data.cable_paths}
    for iface in data.interfaces:
        cp = path_by_id.get(iface._path_id)
        if cp is not None:
            iface._state.fields_cache['_path'] = cp
            iface._path = cp

    # Far ends of every complete path, resolved onto the interface objects
    # loaded above (with device/VLANs already fetched). `connected_endpoints`
    # would refetch each far end bare and cost several queries per cable.
    _resolve_endpoints(data, path_by_id, iface_ct)

    # --- VPN tunnels (physical view) -----------------------------------------
    if view == 'physical':
        from netbox_netlens.graph.tunnels import load_tunnels
        load_tunnels(data, user, [i.pk for i in data.interfaces if getattr(i, 'device_id', None)])

    # --- VLANs -----------------------------------------------------------
    data.vlans = list(VLAN.objects.restrict(user, 'view').select_related('site', 'group'))

    # --- IP addresses assigned to those interfaces ---------------------------
    assigned_cts = [ContentType.objects.get_for_model(Interface)]
    if view == 'logical':
        assigned_cts.append(ContentType.objects.get_for_model(VMInterface))
    ip_qs = IPAddress.objects.restrict(user, 'view')
    data.ip_addresses = list(
        ip_qs.filter(
            Q(assigned_object_type__in=assigned_cts),
            assigned_object_id__in=iface_ids,
        ).select_related('vrf')
    )

    # --- prefixes -----------------------------------------------------------
    # §4.3: all prefixes linked to a loaded VLAN, plus the most specific prefix
    # containing each loaded IP (even when it has no VLAN).
    vlan_ids = [v.pk for v in data.vlans]
    prefix_by_id = {}
    for p in Prefix.objects.restrict(user, 'view').filter(vlan_id__in=vlan_ids):
        prefix_by_id[p.pk] = p
    vrf_ids = {ip.vrf_id for ip in data.ip_addresses if ip.vrf_id is not None}
    if vrf_ids:
        from netaddr import IPNetwork
        candidate_pks = set()
        # prefixes in the VRFs involved (bulk)
        for p in Prefix.objects.restrict(user, 'view').filter(vrf_id__in=vrf_ids):
            candidate_pks.add(p.pk)
            prefix_by_id.setdefault(p.pk, p)
        # match each loaded IP against the candidates, keep only the most specific one
        from collections import defaultdict
        by_vrf = defaultdict(list)
        for pk in candidate_pks:
            by_vrf[prefix_by_id[pk].vrf_id].append(prefix_by_id[pk])
        for ip in data.ip_addresses:
            net = IPNetwork(str(ip.address))
            containing = [p for p in by_vrf.get(ip.vrf_id, ()) if net in IPNetwork(str(p.prefix))]
            if not containing:
                continue
            best = max(containing, key=lambda p: IPNetwork(str(p.prefix)).prefixlen)
            prefix_by_id.setdefault(best.pk, best)
    data.prefixes = sorted(prefix_by_id.values(), key=lambda p: p.pk)

    return data

def _load_hosted_vms(data, user):
    """VMs that run on a drawn device (physical view).

    A VM's host is its `device`; a VM with only a cluster runs on the first
    (by name) drawn device of that cluster. Each VM gets `nl_host`, the host
    device pk. Its interfaces are loaded too, for the VLAN highlight.
    """
    hosts = {d.pk for d in data.devices}
    cluster_host = {}
    for dev in sorted(data.devices, key=lambda d: (d.name or '', d.pk)):
        if dev.cluster_id and dev.cluster_id not in cluster_host:
            cluster_host[dev.cluster_id] = dev.pk
    if not hosts:
        return
    vms = (VirtualMachine.objects.restrict(user, 'view')
           .filter(Q(device_id__in=hosts) | Q(device__isnull=True, cluster_id__in=list(cluster_host)))
           .select_related('cluster', 'role', 'primary_ip4', 'primary_ip6')
           .order_by('name', 'pk'))
    data.vms = []
    for vm in vms:
        vm.nl_host = vm.device_id if vm.device_id in hosts else cluster_host.get(vm.cluster_id)
        if vm.nl_host is not None:
            data.vms.append(vm)
    data.vm_interfaces = list(
        VMInterface.objects.filter(virtual_machine__in=[v.pk for v in data.vms])
        .select_related('virtual_machine', 'untagged_vlan').prefetch_related('tagged_vlans')
    )


def _resolve_endpoints(data, path_by_id, iface_ct):
    from dcim.utils import decompile_path_node
    iface_by_pk = {i.pk: i for i in data.interfaces if getattr(i, 'device_id', None)}
    wanted = {}
    missing = set()
    for iface in data.interfaces:
        if not getattr(iface, 'device_id', None):
            continue
        cp = path_by_id.get(iface._path_id)
        if cp is None or not cp.is_complete or not cp.path:
            continue
        ends = []
        for node in cp.path[-1]:
            ct_id, obj_id = decompile_path_node(node)
            if ct_id != iface_ct.pk:
                continue
            ends.append(obj_id)
            if obj_id not in iface_by_pk:
                missing.add(obj_id)
        wanted[iface.pk] = ends
    if missing:
        # Peers on devices outside the scope (shown in cards only): one query.
        for peer in Interface.objects.filter(pk__in=missing).select_related('device'):
            iface_by_pk[peer.pk] = peer
    data.endpoints = {
        pk: [iface_by_pk[e] for e in ends if e in iface_by_pk] for pk, ends in wanted.items()
    }
