"""Sample network used by the tests and by the netlens_load_sample management command.

Every object gets a deterministic name so tests can assert on ids built from names.
"""
from dcim.choices import DeviceStatusChoices, LinkStatusChoices
from dcim.models import Cable, Device, DeviceRole, DeviceType, Interface, Manufacturer, Site
from ipam.choices import PrefixStatusChoices
from ipam.models import IPAddress, Prefix, VLAN, VRF


def build_sample_network():
    """Create the sample network. Idempotent: does nothing if `core-1` exists."""
    if Device.objects.filter(name='core-1').exists():
        return

    mfr = Manufacturer.objects.create(name='Sample Mfr')
    dt = DeviceType.objects.create(manufacturer=mfr, model='Sample 1', slug='sample-1')

    roles = {}
    for slug, name in [
        ('core-switch', 'Core switch'),
        ('access-switch', 'Access switch'),
        ('router', 'Router'),
        ('firewall', 'Firewall'),
        ('server', 'server'),
        ('access-point', 'Access point'),
        ('patch-panel', 'Patch panel'),
    ]:
        roles[slug] = DeviceRole.objects.create(name=name, slug=slug)

    site = Site.objects.create(name='Rome DC', slug='rome-dc')
    from dcim.models import Location, Rack
    loc_a = Location.objects.create(name='Hall A', site=site)
    rack1 = Rack.objects.create(name='R1', site=site, location=loc_a)
    rack2 = Rack.objects.create(name='R2', site=site, location=loc_a)

    def mkdev(name, role_slug, status=DeviceStatusChoices.STATUS_ACTIVE, site_=site, rack=None, position=None):
        return Device.objects.create(
            name=name, device_type=dt, role=roles[role_slug], status=status, site=site_,
            rack=rack, position=position,
        )

    core_1 = mkdev('core-1', 'core-switch', rack=rack1, position=1)
    fw_1 = mkdev('fw-1', 'firewall', rack=rack1, position=2)
    acc_1 = mkdev('acc-1', 'access-switch', rack=rack2, position=1)
    acc_2 = mkdev('acc-2', 'access-switch', rack=rack2, position=2)
    acc_3 = mkdev('acc-3', 'access-switch', status=DeviceStatusChoices.STATUS_PLANNED, rack=rack2, position=3)
    pp_1 = mkdev('pp-1', 'patch-panel', rack=rack2, position=4)
    ap_1 = mkdev('ap-1', 'access-point')
    lonely_1 = mkdev('lonely-1', 'server')

    srv = [mkdev(f'srv-{n}', 'server') for n in range(1, 11)]

    vrf = VRF.objects.create(name='sample', rd='65000:1')

    vlans = {}
    for vid, name in [(10, 'users'), (20, 'servers'), (30, 'voice'), (99, 'mgmt-orphan')]:
        vlans[vid] = VLAN.objects.create(vid=vid, name=name, site=site)

    prefixes = {}
    prefixes[10] = Prefix.objects.create(prefix='10.0.10.0/24', vlan=vlans[10], vrf=vrf,
                                          status=PrefixStatusChoices.STATUS_ACTIVE)
    prefixes[20] = Prefix.objects.create(prefix='10.0.20.0/24', vlan=vlans[20], vrf=vrf,
                                          status=PrefixStatusChoices.STATUS_ACTIVE)
    Prefix.objects.create(prefix='192.168.255.0/24', vrf=vrf, status=PrefixStatusChoices.STATUS_ACTIVE)  # OOB, no VLAN

    def mkif(name, device, mode=None, untagged=None, tagged=None, speed=None, mtu=None, enabled=True,
             description='', lag=None):
        iface = Interface.objects.create(
            name=name, device=device, mode=mode, untagged_vlan=untagged,
            speed=speed, mtu=mtu, enabled=enabled, description=description, lag=lag,
        )
        if tagged:
            iface.tagged_vlans.set(tagged)
        return iface

    # core-1 Te1/1-2 in LAG Po1 (tagged 10,20,30) <-> acc-1 Te1/1-2 in LAG Po1 (tagged 10,20)
    def mk_lag(dev, name, tagged):
        lag = Interface.objects.create(name=name, device=dev, type='lag', mode='tagged')
        lag.tagged_vlans.set(tagged)
        return lag

    def lag_pair(a_dev, b_dev, a_prefix, b_prefix, a_vlans, b_vlans, count=2):
        lag_a = mk_lag(a_dev, 'Po1', a_vlans)
        lag_b = mk_lag(b_dev, 'Po1', b_vlans)
        for n in range(1, count + 1):
            ia = mkif(f'Te1/{n}', a_dev, mode='tagged', tagged=a_vlans, lag=lag_a)
            ib = mkif(f'Te1/{n}', b_dev, mode='tagged', tagged=b_vlans, lag=lag_b)
            Cable.objects.create(a_terminations=[ia], b_terminations=[ib], status=LinkStatusChoices.STATUS_CONNECTED)

    lag_pair(core_1, acc_1, 'a', 'b', [vlans[10], vlans[20], vlans[30]], [vlans[10], vlans[20]])

    # core-1 Te1/3 tagged 10,20 native 10 <-> acc-2 Te1/1 tagged 10,20,99 native 20
    ia = mkif('Te1/3', core_1, mode='tagged', untagged=vlans[10], tagged=[vlans[10], vlans[20]])
    ib = mkif('Te1/1', acc_2, mode='tagged', untagged=vlans[20], tagged=[vlans[10], vlans[20], vlans[99]])
    Cable.objects.create(a_terminations=[ia], b_terminations=[ib], status=LinkStatusChoices.STATUS_CONNECTED)

    # acc-1 Gi1/0/1-10 access VLAN 20 <-> srv-N eth0 (no mode) with IP 10.0.20.(10+N)/24
    for n in range(1, 11):
        sw_if = mkif(f'Gi1/0/{n}', acc_1, mode='access', untagged=vlans[20])
        host_if = mkif('eth0', srv[n - 1])
        IPAddress.objects.create(address=f'10.0.20.{10 + n}/24', assigned_object=host_if, vrf=vrf)
        Cable.objects.create(a_terminations=[sw_if], b_terminations=[host_if],
                             status=LinkStatusChoices.STATUS_CONNECTED)

    # acc-2 Gi1/0/5: access VLAN 10, no cable, IP 10.0.20.5/24 -> ip_outside_prefix
    acc2_if = mkif('Gi1/0/5', acc_2, mode='access', untagged=vlans[10])
    IPAddress.objects.create(address='10.0.20.5/24', assigned_object=acc2_if, vrf=vrf)

    # duplicate IP 10.0.20.200/24 on srv-1 and srv-2
    for dev in (srv[0], srv[1]):
        iface = Interface.objects.filter(device=dev, name='eth0').first()
        IPAddress.objects.create(address='10.0.20.200/24', assigned_object=iface, vrf=vrf)

    # mgmt0 on every device with an IP in 192.168.255.0/24, no cable;
    # the mgmt IP is also the device's primary_ip4 so the "IP addresses"
    # toggle has something to show.
    all_devices = [core_1, fw_1, acc_1, acc_2, acc_3, pp_1, ap_1, lonely_1] + srv
    for idx, dev in enumerate(all_devices, start=1):
        mgmt = mkif('mgmt0', dev)
        ip = IPAddress.objects.create(address=f'192.168.255.{idx}/24', assigned_object=mgmt, vrf=vrf)
        dev.primary_ip4 = ip
        dev.save()

    # acc-2 Gi1/0/1 (access 10, speed 1G, mtu 1500) <-> pp-1 front 1 ; pp-1 rear 1 <-> ap-1 eth0 (100M, mtu 9000)
    from dcim.models import FrontPort, PortMapping, RearPort
    acc2_gi = mkif('Gi1/0/1', acc_2, mode='access', untagged=vlans[10], speed=1000000, mtu=1500)
    front = FrontPort.objects.create(device=pp_1, name='Front 1')
    rear = RearPort.objects.create(device=pp_1, name='Rear 1')
    # Map front 1 <-> rear 1 so CablePath traces through the patch panel
    PortMapping.objects.create(front_port=front, rear_port=rear, front_port_position=1, rear_port_position=1)
    ap_eth = mkif('eth0', ap_1, speed=100000, mtu=9000)
    # cable acc-2 Gi1/0/1 -> pp-1 front port
    Cable.objects.create(a_terminations=[acc2_gi], b_terminations=[front], status=LinkStatusChoices.STATUS_CONNECTED)
    # cable pp-1 rear port -> ap-1 eth0
    Cable.objects.create(a_terminations=[rear], b_terminations=[ap_eth], status=LinkStatusChoices.STATUS_CONNECTED)

    # acc-1 Gi1/0/48 enabled=False cabled to fw-1 eth1 -> disabled_interface
    acc1_gi48 = mkif('Gi1/0/48', acc_1, enabled=False)
    fw_eth1 = mkif('eth1', fw_1)
    Cable.objects.create(a_terminations=[acc1_gi48], b_terminations=[fw_eth1],
                         status=LinkStatusChoices.STATUS_CONNECTED)

    # planned cable acc-3 <-> core-1 Te1/4
    acc3_if = mkif('Te1/4', acc_3)
    core_te4 = mkif('Te1/4', core_1)
    Cable.objects.create(a_terminations=[acc3_if], b_terminations=[core_te4], status=LinkStatusChoices.STATUS_PLANNED)

    return {
        'site': site, 'devices': all_devices, 'vlans': vlans, 'prefixes': prefixes,
    }

def build_campus_network():
    """A larger campus network (site `milan-campus`) to exercise the layout:
    dual-homed core/distribution/access tiers, a core LAG, two parallel
    non-LAG cables, long device names, a planned AP, VLAN mismatches and a
    12-server group. Idempotent: does nothing if `milan-core-a` exists."""
    if Device.objects.filter(name='milan-core-a').exists():
        return
    mfr, _ = Manufacturer.objects.get_or_create(name='Campus Mfr', defaults={'slug': 'campus-mfr'})
    dt, _ = DeviceType.objects.get_or_create(manufacturer=mfr, model='Campus 1', defaults={'slug': 'campus-1'})
    roles = {}
    for slug, name in [
        ('core-switch', 'Core switch'), ('distribution-switch', 'Distribution switch'),
        ('access-switch', 'Access switch'), ('router', 'Router'), ('firewall', 'Firewall'),
        ('server', 'server'), ('access-point', 'Access point'), ('camera', 'Camera'),
        ('phone', 'Phone'), ('printer', 'Printer'),
    ]:
        roles[slug], _ = DeviceRole.objects.get_or_create(slug=slug, defaults={'name': name})
    site = Site.objects.create(name='Milan Campus', slug='milan-campus')

    def dev(name, role, status=DeviceStatusChoices.STATUS_ACTIVE):
        return Device.objects.create(name=name, device_type=dt, role=roles[role], status=status, site=site)

    vlans = {vid: VLAN.objects.create(vid=vid, name=name, site=site) for vid, name in [
        (10, 'users'), (20, 'servers'), (30, 'voice'), (40, 'cameras'), (50, 'wifi'), (99, 'mgmt')]}
    for vid in (10, 20, 30, 40, 50):
        Prefix.objects.create(prefix=f'10.{vid}.0.0/24', vlan=vlans[vid], status=PrefixStatusChoices.STATUS_ACTIVE)

    def iface(device, name, type_='10gbase-x-sfpp', mode=None, untagged=None, tagged=(), lag=None):
        i = Interface.objects.create(device=device, name=name, type=type_, mode=mode,
                                     untagged_vlan=vlans.get(untagged) if untagged else None, lag=lag)
        if tagged:
            i.tagged_vlans.set([vlans[v] for v in tagged])
        return i

    def cable(a, b, status=LinkStatusChoices.STATUS_CONNECTED):
        Cable.objects.create(a_terminations=[a], b_terminations=[b], status=status)

    trunk = (10, 20, 30, 40, 50, 99)
    core_a, core_b = dev('milan-core-a', 'core-switch'), dev('milan-core-b', 'core-switch')
    fw = dev('milan-fw-1', 'firewall')
    rtr = dev('milan-edge-rtr', 'router')
    dists = [dev(f'milan-dist-{n}', 'distribution-switch') for n in (1, 2)]
    accs = [dev(f'milan-bldg{(n + 1) // 2}-acc-{n:02d}', 'access-switch') for n in range(1, 7)]

    # core LAG: 2x100G
    lag_a = iface(core_a, 'Po10', 'lag', 'tagged', tagged=trunk)
    lag_b = iface(core_b, 'Po10', 'lag', 'tagged', tagged=trunk)
    for n in (1, 2):
        cable(iface(core_a, f'Hu1/0/{n}', '100gbase-x-qsfp28', lag=lag_a),
              iface(core_b, f'Hu1/0/{n}', '100gbase-x-qsfp28', lag=lag_b))
    # firewall dual-homed to the cores, router behind the firewall
    for n, core in enumerate((core_a, core_b), start=1):
        cable(iface(core, 'Te1/0/1', mode='tagged', tagged=trunk), iface(fw, f'eth{n}', mode='tagged', tagged=trunk))
    cable(iface(fw, 'eth0', '1000base-t'), iface(rtr, 'Gi0/0', '1000base-t'))
    # distribution dual-homed to both cores at 40G
    for d_i, dist in enumerate(dists, start=1):
        for c_i, core in enumerate((core_a, core_b), start=1):
            cable(iface(core, f'Fo1/0/{d_i}', '40gbase-x-qsfpp', 'tagged', tagged=trunk),
                  iface(dist, f'Fo1/0/{c_i}', '40gbase-x-qsfpp', 'tagged', tagged=trunk))
    # two parallel (non-LAG) crosslinks between the distribution switches
    for n in (47, 48):
        cable(iface(dists[0], f'Te1/0/{n}', mode='tagged', tagged=trunk),
              iface(dists[1], f'Te1/0/{n}', mode='tagged', tagged=trunk))
    # access switches dual-homed to both distribution switches; acc-04's
    # second uplink misses VLAN 40 on the access side -> vlan_mismatch
    for a_i, acc in enumerate(accs, start=1):
        for d_i, dist in enumerate(dists, start=1):
            acc_vlans = (10, 20, 30, 50, 99) if (a_i == 4 and d_i == 2) else trunk
            cable(iface(dist, f'Te1/0/{a_i}', mode='tagged', tagged=trunk),
                  iface(acc, f'Te1/1/{d_i}', mode='tagged', tagged=acc_vlans))

    # end devices
    def end(acc, port, name, role, vid, status=DeviceStatusChoices.STATUS_ACTIVE, cable_status=None):
        d = dev(name, role, status=status)
        cable(iface(acc, f'Gi1/0/{port}', '1000base-t', 'access', untagged=vid),
              iface(d, 'eth0', '1000base-t'),
              status=cable_status or LinkStatusChoices.STATUS_CONNECTED)
        return d

    for n in range(1, 13):
        end(accs[0], n, f'milan-srv-{n:02d}', 'server', 20)
    end(accs[1], 1, 'milan-ap-lobby', 'access-point', 50)
    end(accs[1], 2, 'milan-cam-entrance', 'camera', 40)
    end(accs[2], 1, 'milan-phone-reception', 'phone', 30)
    end(accs[2], 2, 'milan-printer-floor2', 'printer', 10)
    end(accs[3], 1, 'milan-ap-floor3', 'access-point', 50)
    end(accs[4], 1, 'milan-cam-parking', 'camera', 40)
    end(accs[5], 1, 'milan-ap-roof', 'access-point', 50,
        status=DeviceStatusChoices.STATUS_PLANNED, cable_status=LinkStatusChoices.STATUS_PLANNED)
    add_campus_addresses()
    add_campus_dual_nic_host()
    return {'site': site}


NAS_PORTS = [('milan-bldg1-acc-02', '172.16.10.5/24', 10),
             ('milan-bldg2-acc-03', '172.16.20.5/24', 20)]


def add_campus_dual_nic_host():
    """milan-nas-01: two NICs with an IP each (172.16.10.5, 172.16.20.5),
    cabled to Gi1/0/3 on two access switches. The switch ports are access
    ports, untagged in VLAN 10 and VLAN 20; the NICs have no 802.1Q mode
    (a plain host). No prefix holds the IPs, no primary IP.
    Idempotent; also sets the access VLANs on a NAS loaded before them."""
    from ipam.models import VLAN
    site = Site.objects.filter(slug='milan-campus').first()
    if site is None:
        return
    if not Device.objects.filter(name='milan-nas-01').exists():
        template = Device.objects.get(name='milan-srv-01')
        role, _ = DeviceRole.objects.get_or_create(slug='storage', defaults={'name': 'Storage'})
        nas = Device.objects.create(name='milan-nas-01', device_type=template.device_type, role=role,
                                    status=DeviceStatusChoices.STATUS_ACTIVE, site=site)
        for n, (switch, address, _vid) in enumerate(NAS_PORTS):
            nic = Interface.objects.create(device=nas, name=f'eth{n}', type='1000base-t')
            port = Interface.objects.create(device=Device.objects.get(name=switch), name='Gi1/0/3',
                                            type='1000base-t')
            Cable.objects.create(a_terminations=[port], b_terminations=[nic],
                                 status=LinkStatusChoices.STATUS_CONNECTED)
            IPAddress.objects.create(address=address, assigned_object=nic)
    for switch, _address, vid in NAS_PORTS:
        port = Interface.objects.get(device__name=switch, name='Gi1/0/3')
        if port.mode != 'access':
            port.mode = 'access'
            port.untagged_vlan = VLAN.objects.get(site=site, vid=vid)
            port.save()


def add_campus_addresses():
    """IP addresses for the campus: a management SVI (primary IP) on every
    network device, and an address in its VLAN on each end device's eth0.
    Servers get no primary IP, as in many real NetBox instances.
    Idempotent, so it also upgrades campus data loaded before it existed."""
    site = Site.objects.filter(slug='milan-campus').first()
    if site is None or IPAddress.objects.filter(address='10.99.0.1/24').exists():
        return
    infra = ['milan-core-a', 'milan-core-b', 'milan-fw-1', 'milan-edge-rtr',
             'milan-dist-1', 'milan-dist-2'] + [f'milan-bldg{(n + 1) // 2}-acc-{n:02d}' for n in range(1, 7)]
    for host, name in enumerate(infra, start=1):
        device = Device.objects.get(name=name)
        svi, _ = Interface.objects.get_or_create(device=device, name='Vlan99', defaults={'type': 'virtual'})
        ip = IPAddress.objects.create(address=f'10.99.0.{host}/24', assigned_object=svi)
        device.primary_ip4 = ip
        device.save()
    host_by_vid = {}
    end_devices = Device.objects.filter(site=site, name__regex=r'^milan-(srv|ap|cam|phone|printer)-').order_by('name')
    for device in end_devices:
        eth0 = Interface.objects.filter(device=device, name='eth0').first()
        peer = eth0.link_peers[0] if eth0 and eth0.link_peers else None
        vid = peer.untagged_vlan.vid if peer is not None and peer.untagged_vlan else None
        if vid is None:
            continue
        host_by_vid[vid] = host_by_vid.get(vid, 10) + 1
        ip = IPAddress.objects.create(address=f'10.{vid}.0.{host_by_vid[vid]}/24', assigned_object=eth0)
        if not device.name.startswith('milan-srv-'):
            device.primary_ip4 = ip
            device.save()


def add_sample_tunnels():
    """VPN tunnels on the sample sites. Idempotent.

    * rome-mgmt-gre: GRE between core-1 and fw-1 (both in rome-dc).
    * rome-milan: IPsec site-to-site, fw-1 <-> milan-fw-1, with outside IPs
      and an IPsec profile; each site sees the other end as an external box.
    * milan-branches: WireGuard hub-and-spoke, hub milan-edge-rtr, spokes
      milan-fw-1 and two branch routers on their own sites (naples, turin).
    """
    from vpn.models import (
        IKEPolicy, IKEProposal, IPSecPolicy, IPSecProfile, IPSecProposal, Tunnel, TunnelTermination,
    )

    def tunnel_iface(device_name, name):
        device = Device.objects.get(name=device_name)
        iface, _ = Interface.objects.get_or_create(device=device, name=name, defaults={'type': 'virtual'})
        return iface

    def outside_ip(device_name, address):
        device = Device.objects.get(name=device_name)
        iface, _ = Interface.objects.get_or_create(device=device, name='outside', defaults={'type': '1000base-t'})
        ip, _ = IPAddress.objects.get_or_create(address=address, defaults={'assigned_object': iface})
        return ip

    def terminate(tunnel, iface, role='peer', ip=None):
        TunnelTermination.objects.create(tunnel=tunnel, role=role, termination=iface, outside_ip=ip)

    if Device.objects.filter(name='core-1').exists() and not Tunnel.objects.filter(name='rome-mgmt-gre').exists():
        gre = Tunnel.objects.create(name='rome-mgmt-gre', status='active', encapsulation='gre', tunnel_id=10,
                                    description='Out-of-band management path')
        terminate(gre, tunnel_iface('core-1', 'Tunnel10'))
        terminate(gre, tunnel_iface('fw-1', 'Tunnel10'))

    if not Device.objects.filter(name='milan-fw-1').exists() or not Device.objects.filter(name='fw-1').exists():
        return

    if not Tunnel.objects.filter(name='rome-milan').exists():
        ike_prop, _ = IKEProposal.objects.get_or_create(
            name='ike-aes256-sha256', defaults={'authentication_method': 'preshared-keys',
                                                'encryption_algorithm': 'aes-256-cbc',
                                                'authentication_algorithm': 'hmac-sha256', 'group': 14})
        ike, _ = IKEPolicy.objects.get_or_create(name='ike-v2', defaults={'version': 2})
        ike.proposals.add(ike_prop)
        esp_prop, _ = IPSecProposal.objects.get_or_create(
            name='esp-aes256-gcm', defaults={'encryption_algorithm': 'aes-256-gcm'})
        esp, _ = IPSecPolicy.objects.get_or_create(name='esp-pfs14', defaults={'pfs_group': 14})
        esp.proposals.add(esp_prop)
        profile, _ = IPSecProfile.objects.get_or_create(
            name='site-to-site', defaults={'mode': 'esp', 'ike_policy': ike, 'ipsec_policy': esp})
        ipsec = Tunnel.objects.create(name='rome-milan', status='active', encapsulation='ipsec-tunnel',
                                      ipsec_profile=profile, description='Site-to-site VPN')
        terminate(ipsec, tunnel_iface('fw-1', 'Tunnel1'), ip=outside_ip('fw-1', '198.51.100.1/24'))
        terminate(ipsec, tunnel_iface('milan-fw-1', 'Tunnel1'), ip=outside_ip('milan-fw-1', '203.0.113.1/24'))

    if not Tunnel.objects.filter(name='milan-branches').exists():
        hub = Device.objects.get(name='milan-edge-rtr')
        wg = Tunnel.objects.create(name='milan-branches', status='active', encapsulation='wireguard',
                                   description='Branch offices')
        terminate(wg, tunnel_iface('milan-edge-rtr', 'wg0'), role='hub',
                  ip=outside_ip('milan-edge-rtr', '203.0.113.2/24'))
        terminate(wg, tunnel_iface('milan-fw-1', 'wg0'), role='spoke')
        for n, (slug, name) in enumerate([('naples-branch', 'Naples Branch'), ('turin-branch', 'Turin Branch')],
                                         start=1):
            site, _ = Site.objects.get_or_create(slug=slug, defaults={'name': name})
            router = Device.objects.create(name=f'{slug.split("-")[0]}-rtr', device_type=hub.device_type,
                                           role=hub.role, status=DeviceStatusChoices.STATUS_ACTIVE, site=site)
            wg0 = Interface.objects.create(device=router, name='wg0', type='virtual')
            terminate(wg, wg0, role='spoke', ip=outside_ip(router.name, f'192.0.2.{n}/24'))


def add_sample_remote_access():
    """milan-remote-access: WireGuard remote access, hub milan-edge-rtr, and
    three laptops in milan-campus whose only link is that tunnel (no cable),
    like the VPN clients of a home or office router. Idempotent."""
    from vpn.models import Tunnel, TunnelTermination

    hub = Device.objects.filter(name='milan-edge-rtr').first()
    if hub is None or Tunnel.objects.filter(name='milan-remote-access').exists():
        return
    template = Device.objects.filter(site=hub.site, role__slug='access-point').first() or hub
    role, _ = DeviceRole.objects.get_or_create(slug='laptop', defaults={'name': 'Laptop'})
    wg = Tunnel.objects.create(name='milan-remote-access', status='active', encapsulation='wireguard',
                               description='Remote workers')
    hub_iface, _ = Interface.objects.get_or_create(device=hub, name='wg1', defaults={'type': 'virtual'})
    TunnelTermination.objects.create(tunnel=wg, role='hub', termination=hub_iface)
    for n in range(1, 4):
        laptop = Device.objects.create(name=f'milan-laptop-0{n}', device_type=template.device_type, role=role,
                                       status=DeviceStatusChoices.STATUS_ACTIVE, site=hub.site)
        wg0 = Interface.objects.create(device=laptop, name='wg0', type='virtual')
        TunnelTermination.objects.create(tunnel=wg, role='spoke', termination=wg0)


def add_campus_duplicate_name():
    """A second `ap-1`, in milan-campus (rome-dc has one too), cabled to
    milan-bldg3-acc-06 Gi1/0/9: with both sites drawn, each box shows its
    site under the name. Idempotent; also moves an `ap-1` left on another
    switch by an earlier version onto acc-06."""
    site = Site.objects.filter(slug='milan-campus').first()
    rome_ap = Device.objects.filter(name='ap-1', site__slug='rome-dc').first()
    if site is None or rome_ap is None:
        return
    switch = Device.objects.get(name='milan-bldg3-acc-06')
    ap = Device.objects.filter(name='ap-1', site=site).first()
    if ap is None:
        ap = Device.objects.create(name='ap-1', site=site, device_type=rome_ap.device_type, role=rome_ap.role,
                                   status=DeviceStatusChoices.STATUS_ACTIVE)
    nic, _ = Interface.objects.get_or_create(device=ap, name='eth0', defaults={'type': '1000base-t'})
    if nic.cable is not None:
        peer = nic.link_peers[0] if nic.link_peers else None
        if getattr(peer, 'device_id', None) == switch.pk:
            return
        nic.cable.delete()
        nic.refresh_from_db()
    port, _ = Interface.objects.get_or_create(device=switch, name='Gi1/0/9', defaults={'type': '1000base-t'})
    Cable.objects.create(a_terminations=[port], b_terminations=[nic], status=LinkStatusChoices.STATUS_CONNECTED)


def add_campus_vms():
    """milan-vmware: a cluster on milan-srv-01 and milan-srv-02. srv-01 runs
    3 VMs, srv-02 runs 9 (more than the group threshold, so they collapse
    into "9 VMs"), and milan-vm-unpinned has the cluster but no host (it is
    drawn under the cluster's first host). Idempotent."""
    from virtualization.models import Cluster, ClusterType, VirtualMachine

    hosts = list(Device.objects.filter(name__in=['milan-srv-01', 'milan-srv-02']).order_by('name'))
    if len(hosts) != 2 or Cluster.objects.filter(name='milan-vmware').exists():
        return
    ctype, _ = ClusterType.objects.get_or_create(name='VMware vSphere', defaults={'slug': 'vmware-vsphere'})
    cluster = Cluster.objects.create(name='milan-vmware', type=ctype, scope=hosts[0].site)
    for host in hosts:
        host.cluster = cluster
        host.save()
    role, _ = DeviceRole.objects.get_or_create(slug='vm-server', defaults={'name': 'VM server', 'vm_role': True})
    names = {hosts[0]: ['milan-web-01', 'milan-db-01', 'milan-app-01'],
             hosts[1]: [f'milan-ci-runner-{n:02d}' for n in range(1, 10)]}
    for host, vm_names in names.items():
        for name in vm_names:
            VirtualMachine.objects.create(name=name, cluster=cluster, device=host, site=host.site, role=role,
                                          status='active')
    VirtualMachine.objects.create(name='milan-vm-unpinned', cluster=cluster, site=hosts[0].site, status='active')
