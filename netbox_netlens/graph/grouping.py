"""End-device grouping for the physical view (IMPLEMENTATION.md §8.4)."""
from netbox_netlens.settings import get_setting


def pluralize_role(name):
    if name.endswith('s'):
        return name
    if name.endswith('y'):
        return name[:-1] + 'ies'
    return name + 's'


def group_end_devices(nodes, lines, threshold=None):
    """Collapse end devices that have exactly one neighbor into a group node per switch.

    `nodes` and `lines` are the physical-view output lists (mutated in place).
    Returns the list of created group dicts.
    """
    if threshold is None:
        threshold = get_setting('group_threshold')

    # neighbor counts per node id
    neighbors = {}
    for line in lines:
        neighbors.setdefault(line['source'], set()).add(line['target'])
        neighbors.setdefault(line['target'], set()).add(line['source'])

    end_nodes = [n for n in nodes if n['tier'] == 3 and n['kind'] in ('device', 'vm')]
    by_switch = {}
    for node in end_nodes:
        nbrs = neighbors.get(node['id'], set())
        if len(nbrs) == 1:
            switch_id = next(iter(nbrs))
            by_switch.setdefault(switch_id, []).append(node)

    groups = []
    for switch_id, members in by_switch.items():
        if len(members) <= threshold:
            continue
        members.sort(key=lambda n: n['id'])
        switch_node = next((n for n in nodes if n['id'] == switch_id), None)
        role_names = set()
        for m in members:
            role = m.get('role_name') or ''
            role_names.add(role)
        if len(role_names) == 1 and role_names != {''}:
            label = f'{len(members)} {pluralize_role(next(iter(role_names)))}'
        else:
            label = f'{len(members)} devices'
        group_id = f'group:{switch_id}'
        groups.append({
            'id': group_id,
            'parent': switch_id,
            'label': label,
            'members': [m['id'] for m in members],
        })
        for m in members:
            m['group'] = group_id
    return groups