#!/usr/bin/env python3
"""GET-only fetch of a real NetBox instance into data/ (git-ignored).

Reads NETBOX_URL and NETBOX_TOKEN from the environment (or a .env file next to
the repo root). Never writes anything back to the instance.
"""
import json
import os
import sys
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ENDPOINTS = [
    'dcim/sites', 'dcim/locations', 'dcim/racks', 'dcim/device-roles', 'dcim/devices',
    'dcim/interfaces', 'dcim/front-ports', 'dcim/rear-ports', 'dcim/cables',
    'ipam/vlans', 'ipam/vlan-groups', 'ipam/vrfs', 'ipam/prefixes', 'ipam/ip-addresses',
    'virtualization/virtual-machines', 'virtualization/interfaces',
]


def read_env():
    url = token = None
    env_file = os.path.join(REPO, '.env')
    values = {}
    if os.path.exists(env_file):
        with open(env_file) as fh:
            for line in fh:
                line = line.strip().lstrip('﻿')
                if '=' in line and not line.startswith('#'):
                    key, _, val = line.partition('=')
                    values[key.strip()] = val.strip().strip('"').strip("'")
    url = os.environ.get('NETBOX_URL') or values.get('NETBOX_URL')
    token = os.environ.get('NETBOX_TOKEN') or values.get('NETBOX_TOKEN')
    if not url or not token:
        sys.exit('NETBOX_URL and NETBOX_TOKEN must be set (in .env or environment)')
    token = token.replace('\r', '')
    for scheme in ('Bearer ', 'Token '):
        if token.startswith(scheme):
            token = token[len(scheme):]
    return url.rstrip('/'), token


def get(url, token, path):
    req = urllib.request.Request(url + '/api/' + path + '/?limit=1000',
                                 headers={'Authorization': 'Bearer ' + token,
                                          'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def main():
    base, token = read_env()
    outdir = os.path.join(REPO, 'data')
    os.makedirs(outdir, exist_ok=True)
    for endpoint in ENDPOINTS:
        page = 1
        results = []
        url_path = endpoint
        total = None
        while url_path:
            data = get(base, token, url_path)
            results.extend(data.get('results', []))
            total = data.get('count')
            url_path = data.get('next')
            url_path = url_path.replace(base, '') if url_path else ''
            if url_path.startswith('/api/'):
                url_path = url_path[len('/api/'):]
            print(f'{endpoint}: {len(results)}/{total}')
        name = endpoint.replace('/', '_') + '.json'
        with open(os.path.join(outdir, name), 'w') as fh:
            json.dump(results, fh)
        print(f'saved data/{name} ({len(results)} objects)')


if __name__ == '__main__':
    main()