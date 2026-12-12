"""Check the built packages before anything is published (R9, R20, R23, R27).

Usage: python dev/ci/check_dist.py <dist dir> <version>

- exactly one wheel and one sdist, both named with <version>;
- the wheel carries the static files and templates the plugin needs;
- it ships only what runs: no tests, dev tools, secrets or local files.
"""
import sys
import tarfile
import zipfile
from pathlib import Path

REQUIRED = (
    'netbox_netlens/__init__.py',
    'netbox_netlens/sample.py',
    'netbox_netlens/static/netbox_netlens/js/physical.js',
    'netbox_netlens/static/netbox_netlens/css/netlens.css',
    'netbox_netlens/static/netbox_netlens/vendor/d3.min.js',
    'netbox_netlens/templates/netbox_netlens/topology.html',
)
FORBIDDEN_PARTS = ('tests', 'dev', 'data', 'exports', 'screenshots', '__pycache__')
FORBIDDEN_NAMES = ('.env', 'PROJECT.md', 'IMPLEMENTATION.md', 'PROGRESS.md', 'NOTES.md')


def fail(msg):
    print('check_dist: ' + msg)
    sys.exit(1)


def main(dist, version):
    dist = Path(dist)
    wheels = list(dist.glob('*.whl'))
    sdists = list(dist.glob('*.tar.gz'))
    if len(wheels) != 1 or len(sdists) != 1:
        fail(f'expected one wheel and one sdist in {dist}, found {wheels + sdists}')
    for f in wheels + sdists:
        if f'-{version}' not in f.name:
            fail(f'{f.name} does not carry version {version}')

    names = zipfile.ZipFile(wheels[0]).namelist()
    for need in REQUIRED:
        if need not in names:
            fail(f'{need} missing from the wheel')
    sdist_names = [n.split('/', 1)[-1] for n in tarfile.open(sdists[0]).getnames()]
    for label, files in (('wheel', names), ('sdist', sdist_names)):
        for n in files:
            parts = n.split('/')
            if parts[-1] in FORBIDDEN_NAMES or parts[-1].startswith('.env') or (
                    label == 'wheel' and any(p in FORBIDDEN_PARTS for p in parts[:-1])):
                fail(f'{n} must not ship in the {label}')
    print(f'check_dist: {wheels[0].name} ({len(names)} files) and {sdists[0].name} OK')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        fail(__doc__)
    main(sys.argv[1], sys.argv[2])
