"""All DB queries for the graph builder live here (IMPLEMENTATION.md §4.3).

Every queryset is `.restrict(user, 'view')`. The view builders in
physical.py / logical.py are pure functions of a `Data` snapshot.
"""
from dataclasses import dataclass, field

from django.contrib.contenttypes.models import ContentType
from django.db.models import Q

from circuits.models import Circuit, CircuitTermination
from dcim.models import (
    Cable, CableTermination, CablePath, Device, DeviceRole, FrontPort,
    Interface, PowerFeed, PowerPanel, PowerPort, RearPort,
)
from ipam.models import IPAddress, Prefix, VLAN, VLANGroup, VRF
from virtualization.models import VirtualMachine, VMInterface


@dataclass
class Data:
    user: object = None
    view: str = 'physical'
    options: dict = field(default_factory=dict)
    devices: list = field(default_factory=list)
    interfaces: list = field(default_factory=list)
    cables: list = field(default_factory=list)
    vlans: list = field(default_factory=list)
    prefixes: list = field(default_factory=list)
    ip_addresses: list = field(default_factory=list)
    vms: list = field(default_factory=list)
    vm_interfaces: list = field(default_factory=list)
    circuits: list = field(default_factory=list)
    front_ports: list = field(default_factory=list)
    rear_ports: list = field(default_factory=list)
    wireless_links: list = field(default_factory=list)
    power_feeds: list = field(default_factory=list)
    power_panels: list = field(default_factory=list)
    fhrp_assignments: list = field(default_factory=list)
    ip_ranges: list = field(default_factory=list)
    # interface pk -> far-end interface objects of its complete cable path
    endpoints: dict = field(default_factory=dict)