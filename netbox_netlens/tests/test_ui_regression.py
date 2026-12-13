"""Browser regression tests for the NetLens drawing (Playwright, headless Chromium).

Each test pins a reported or reviewed UI bug so it cannot silently come back:

* dragged nodes must keep their position when a VLAN chip, a toggle or a
  group expansion redraws the canvas (they used to snap back), and the zoom
  must survive those redraws;
* links end on the box border; labels fit inside their boxes; icons are
  tinted (they were black, invisible in dark mode); pills do not overlap;
* a collapsed group is linked to its switch;
* the filters tab, Apply, unchecked options (sent as 0) and scope links;
* the floating popover (not a sidebar), Escape, selection highlight;
* saved positions survive a reload and Reset positions restores the layout;
* zoom buttons and Fit; the findings list jumps to the object; SVG export;
* the page works at phone, tablet, laptop and desktop sizes.

They run against the dev server (NETLENS_BASE_URL, default
http://127.0.0.1:8000) and its database, which must contain the sample
networks (`manage.py netlens_load_sample --campus`). They are skipped when
the server is not reachable, unless NETLENS_UI_REQUIRED=1 (CI): then a
missing server, browser or sample site is a failure, not a skip.
"""
import json
import os
import unittest

from django.test import SimpleTestCase

BASE_URL = os.environ.get('NETLENS_BASE_URL', 'http://127.0.0.1:8000')
USERNAME = os.environ.get('NETLENS_USER', 'probe12')
PASSWORD = os.environ.get('NETLENS_PASSWORD', 'admin')
UI_REQUIRED = os.environ.get('NETLENS_UI_REQUIRED') == '1'


def _unavailable(reason):
    if UI_REQUIRED:
        raise AssertionError(reason + ' (NETLENS_UI_REQUIRED=1)')
    raise unittest.SkipTest(reason)

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

# The django-debug-toolbar of the dev server can cover the page; hide it.
HIDE_DEBUG_TOOLBAR = """
document.addEventListener('DOMContentLoaded', () => {
  const s = document.createElement('style');
  s.textContent = '#djDebug, #djDebugRoot { display: none !important; }';
  document.head.appendChild(s);
});
"""

READY = """() => window.NetLens && NetLens.currentData &&
  document.querySelectorAll('#netlens-canvas g.node').length > 0 &&
  Object.keys(NetLens.physical._positions()).length > 0"""

# Node box in layer coordinates + its label/text metrics, by node id.
NODES_JS = """() => [...document.querySelectorAll('#netlens-canvas g.node')].map(g => {
  const m = (g.getAttribute('transform') || '').match(/translate\\(([-\\d.e]+)[ ,]+([-\\d.e]+)\\)/);
  const r = g.querySelector('rect');
  const t = g.querySelector('.nl-node-label');
  const tb = t.getBBox();
  return {id: g.dataset.id, label: t.textContent, x: +m[1], y: +m[2],
          w: +r.getAttribute('width'), h: +r.getAttribute('height'),
          textRight: tb.x + tb.width, cls: g.getAttribute('class')};
})"""


def _server_reachable():
    try:
        import urllib.request
        urllib.request.urlopen(BASE_URL + '/login/', timeout=10)
        return True
    except Exception:
        return False


class BrowserTestCase(SimpleTestCase):
    """Logs in once; every test gets a fresh browser context (own viewport)."""

    viewport = {'width': 1600, 'height': 1000}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pw = cls.browser = None
        try:
            if sync_playwright is None:
                _unavailable('playwright is not installed')
            if not _server_reachable():
                _unavailable('dev server not reachable at %s' % BASE_URL)
            cls.pw = sync_playwright().start()
            cls.browser = cls.pw.chromium.launch()
            ctx = cls.browser.new_context()
            ctx.add_init_script(HIDE_DEBUG_TOOLBAR)
            page = ctx.new_page()
            page.goto(BASE_URL + '/login/')
            page.fill('input[name="username"]', USERNAME)
            page.fill('input[name="password"]', PASSWORD)
            page.click('button[type="submit"]')
            page.wait_for_load_state('networkidle')
            cls.storage = ctx.storage_state()
            ctx.close()
        except BaseException:
            # A Playwright left running would make every later class fail
            # with "Sync API inside the asyncio loop", hiding the real error.
            cls._stop_browser()
            super().tearDownClass()
            raise

    @classmethod
    def _stop_browser(cls):
        for obj, method in ((cls.browser, 'close'), (cls.pw, 'stop')):
            if obj is not None:
                try:
                    getattr(obj, method)()
                except Exception:
                    pass
        cls.pw = cls.browser = None

    @classmethod
    def tearDownClass(cls):
        cls._stop_browser()
        super().tearDownClass()

    def setUp(self):
        self.ctx = self.browser.new_context(viewport=self.viewport, storage_state=self.storage)
        self.ctx.add_init_script(HIDE_DEBUG_TOOLBAR)
        self.page = self.ctx.new_page()
        self.errors = []
        self.page.on('pageerror', lambda err: self.errors.append(str(err)))

    def tearDown(self):
        self.ctx.close()
        self.assertEqual(self.errors, [], 'JavaScript errors on the page')

    # --- helpers -------------------------------------------------------------
    def open(self, query='site=rome-dc', wait=True):
        self.page.goto(BASE_URL + '/plugins/netlens/?' + query)
        if wait:
            self.page.wait_for_function(READY, timeout=20000)
            self.page.wait_for_timeout(250)

    def require_site(self, slug):
        resp = self.page.request.get(BASE_URL + '/api/plugins/netlens/graph/?count_only=1&site=' + slug)
        if resp.status != 200 or not resp.json().get('device_count'):
            _unavailable('site %s not loaded (manage.py netlens_load_sample --campus)' % slug)

    def nodes(self):
        return self.page.evaluate(NODES_JS)

    def positions(self):
        return self.page.evaluate('() => JSON.parse(JSON.stringify(NetLens.physical._positions()))')

    def node_center(self, node_id):
        box = self.page.locator('#netlens-canvas g.node[data-id="%s"] rect' % node_id).bounding_box()
        return box['x'] + box['width'] / 2, box['y'] + box['height'] / 2

    def node_id(self, label):
        return next(n['id'] for n in self.nodes() if n['label'] == label)

    def drag(self, node_id, dx, dy):
        x, y = self.node_center(node_id)
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x + dx, y + dy, steps=8)
        self.page.mouse.up()
        self.page.wait_for_timeout(150)

    def zoom_transform(self):
        return self.page.evaluate(
            "() => document.querySelector('#netlens-canvas .zoom-layer').getAttribute('transform')")

    def click_chip(self, index=0):
        chips = self.page.query_selector_all('#netlens-vlan-chips .nl-chip[data-vid]')
        chips[index].click()
        self.page.wait_for_timeout(150)
        return chips[index]

    def assert_text_inside_boxes(self):
        # Labels and IP lines (incl. the "+N" of milan-nas-01) stay inside
        # their box at the zoom the drawing is shown at.
        outside = self.page.evaluate("""() =>
          [...document.querySelectorAll('#netlens-canvas g.node')].flatMap(g => {
            const r = g.querySelector('rect').getBBox();
            return [...g.querySelectorAll('text.nl-node-label, text.nl-node-sublabel, text.nl-node-detail')]
              .map(t => ({text: t.textContent, gap: r.x + r.width - (t.getBBox().x + t.getBBox().width)}))
              .filter(x => x.gap < 6);
          })""")
        self.assertEqual(outside, [], 'text touching or past the box border')


class PositionsSurviveRedrawTest(BrowserTestCase):
    """Reported bug: changing the VLAN put moved items back where they were."""

    def assertSamePosition(self, before, after, msg):
        self.assertAlmostEqual(before[0], after[0], delta=0.5, msg=msg)
        self.assertAlmostEqual(before[1], after[1], delta=0.5, msg=msg)

    def test_dragged_node_keeps_position_through_every_redraw(self):
        self.open()
        node = self.node_id('acc-2')
        start = self.positions()[node]
        self.drag(node, 160, 70)
        moved = self.positions()[node]
        self.assertGreater(abs(moved[0] - start[0]) + abs(moved[1] - start[1]), 50, 'drag did not move the node')

        transform = self.zoom_transform()
        self.click_chip(0)
        self.assertSamePosition(moved, self.positions()[node], 'VLAN chip moved the node back')
        self.assertEqual(transform, self.zoom_transform(), 'VLAN chip reset the zoom')
        # ...and the DOM agrees with the store
        dom = next(n for n in self.nodes() if n['id'] == node)
        self.assertAlmostEqual(dom['x'] + dom['w'] / 2, moved[0], delta=0.5)

        self.page.click('#netlens-vlan-chips .nl-chip:not([data-vid])')  # All VLANs
        self.page.wait_for_timeout(100)
        self.assertSamePosition(moved, self.positions()[node], '"All VLANs" moved the node back')

        self.page.click('label[for="netlens-if-names"]')
        self.page.wait_for_timeout(100)
        self.assertSamePosition(moved, self.positions()[node], 'interface-name toggle moved the node')
        self.page.click('label[for="netlens-ips"]')
        self.page.wait_for_timeout(100)
        self.assertSamePosition(moved, self.positions()[node], 'IP toggle moved the node')

        others = {k: v for k, v in self.positions().items() if not k.startswith('group')}
        self.page.click('#netlens-canvas g.node.nl-group')
        self.page.wait_for_timeout(150)
        after_expand = self.positions()
        for nid, pos in others.items():
            self.assertSamePosition(pos, after_expand[nid], 'expanding a group moved %s' % nid)
        self.page.click('#netlens-collapse-groups')
        self.page.wait_for_timeout(150)
        self.assertSamePosition(moved, self.positions()[node], 'collapsing groups moved the node')

    def test_labels_follow_a_dragged_node(self):
        self.open()
        node = self.node_id('acc-2')
        lines = self.page.evaluate("""(id) => NetLens.currentData.lines
            .filter(l => l.source === id || l.target === id).map(l => l.id)""", node)
        self.assertTrue(lines)
        before = self.page.evaluate("""() => [...document.querySelectorAll('g.nl-pill')]
            .map(p => p.getAttribute('transform'))""")
        self.drag(node, 120, 90)
        after = self.page.evaluate("""() => [...document.querySelectorAll('g.nl-pill')]
            .map(p => p.getAttribute('transform'))""")
        self.assertNotEqual(before, after, 'no pill moved with its node')
        # every visible pill still sits on its link (within a few px)
        worst = self.page.evaluate("""() => {
          let worst = 0;
          document.querySelectorAll('g.nl-pill').forEach(p => {
            if (p.style.display === 'none') return;
            const id = p.__data__.line.id;
            const path = document.querySelector('path.nl-line[data-id="' + CSS.escape(id) + '"]');
            const m = p.getAttribute('transform').match(/translate\\(([-\\d.e]+),([-\\d.e]+)\\)/);
            const x = +m[1], y = +m[2];
            const len = path.getTotalLength();
            let best = Infinity;
            for (let i = 0; i <= 200; i++) {
              const q = path.getPointAtLength(len * i / 200);
              best = Math.min(best, Math.hypot(q.x - x, q.y - y));
            }
            worst = Math.max(worst, best);
          });
          return worst;
        }""")
        self.assertLess(worst, 4, 'a pill drifted off its link after the drag')


class DrawingTest(BrowserTestCase):
    def test_links_end_on_the_box_border(self):
        self.open()
        result = self.page.evaluate("""() => {
          const boxes = {};
          document.querySelectorAll('#netlens-canvas g.node').forEach(g => {
            const m = g.getAttribute('transform').match(/translate\\(([-\\d.e]+)[ ,]+([-\\d.e]+)\\)/);
            const r = g.querySelector('rect');
            boxes[g.dataset.id] = {x: +m[1], y: +m[2], w: +r.getAttribute('width'), h: +r.getAttribute('height')};
          });
          function onBorder(p, b) {
            const e = 0.6;
            const inX = p[0] >= b.x - e && p[0] <= b.x + b.w + e;
            const inY = p[1] >= b.y - e && p[1] <= b.y + b.h + e;
            const vert = Math.abs(p[0] - b.x) < e || Math.abs(p[0] - b.x - b.w) < e;
            const horiz = Math.abs(p[1] - b.y) < e || Math.abs(p[1] - b.y - b.h) < e;
            return (vert && inY) || (horiz && inX);
          }
          let bad = [];
          let n = 0;
          NetLens.currentData.lines.forEach(l => {
            const path = document.querySelector('path.nl-line[data-id="' + CSS.escape(l.id) + '"]');
            if (!path) return;
            n += 1;
            const nums = path.getAttribute('d').match(/-?[\\d.]+(e-?\\d+)?/g).map(Number);
            const p1 = [nums[0], nums[1]], p2 = [nums[nums.length - 2], nums[nums.length - 1]];
            if (!onBorder(p1, boxes[l.source]) || !onBorder(p2, boxes[l.target])) bad.push(l.id);
          });
          return {n, bad};
        }""")
        self.assertGreater(result['n'], 0)
        self.assertEqual(result['bad'], [], 'links not ending on their node box borders')

    def test_labels_fit_inside_their_boxes(self):
        for site in ('rome-dc', 'milan-campus'):
            self.require_site(site)
            self.open('site=' + site)
            overflowing = [n['label'] for n in self.nodes() if n['textRight'] > n['w'] - 4]
            self.assertEqual(overflowing, [], '%s: labels overflow their box' % site)

    def test_icons_are_tinted_not_black(self):
        self.open()
        fills = self.page.evaluate("""() => [...document.querySelectorAll('.nl-node-icon')]
            .map(i => getComputedStyle(i).fill)""")
        self.assertTrue(fills)
        self.assertNotIn('rgb(0, 0, 0)', fills)

    def test_collapsed_group_is_linked_to_its_switch(self):
        self.open()
        group = self.page.evaluate("() => NetLens.currentData.groups[0]")
        path = self.page.query_selector('path.nl-line[data-id="groupline:%s"]' % group['id'])
        self.assertIsNotNone(path, 'the collapsed group node has no link to its switch')

    def assert_no_box_overlaps(self):
        nodes = self.nodes()
        hits = []
        for i, a in enumerate(nodes):
            for b in nodes[i + 1:]:
                if (a['x'] < b['x'] + b['w'] and b['x'] < a['x'] + a['w']
                        and a['y'] < b['y'] + b['h'] and b['y'] < a['y'] + a['h']):
                    hits.append((a['label'], b['label']))
        self.assertEqual(hits, [], 'boxes overlap')

    def test_expanded_group_does_not_cover_other_boxes(self):
        # Reported: opening the 12-server group on milan-campus put the
        # servers on top of the next switch's AP and camera.
        self.require_site('milan-campus')
        for size in ((1600, 1000), (390, 844)):
            with self.subTest(size=size):
                self.page.set_viewport_size({'width': size[0], 'height': size[1]})
                self.open('site=milan-campus')
                self.page.locator('#netlens-canvas g.node.nl-group').first.dispatch_event('click')
                self.page.wait_for_timeout(600)
                self.assertGreater(len([n for n in self.nodes() if 'milan-srv-' in n['label']]), 10)
                self.assert_no_box_overlaps()
                # and the revealed servers are on screen
                visible = self.page.evaluate("""() => {
                  const c = document.getElementById('netlens-canvas').getBoundingClientRect();
                  return [...document.querySelectorAll('#netlens-canvas g.node')]
                    .filter(g => g.textContent.includes('milan-srv-'))
                    .some(g => { const r = g.getBoundingClientRect();
                      return r.right > c.left && r.left < c.right && r.bottom > c.top && r.top < c.bottom; });
                }""")
                self.assertTrue(visible, 'expanded servers are off screen')

    def test_vm_switch_draws_vms_below_their_hosts(self):
        self.require_site('milan-campus')
        self.open('site=rome-dc')
        self.assertFalse(self.page.is_visible('#netlens-vms'), 'VM switch shown without VMs')
        for size in ((1600, 1000), (390, 844)):
            with self.subTest(size=size):
                self.page.set_viewport_size({'width': size[0], 'height': size[1]})
                self.open('site=milan-campus')
                self.assertFalse([n for n in self.nodes() if n['label'].startswith('milan-web-')])
                self.page.click('#netlens-vms')
                self.page.wait_for_function(
                    "() => document.querySelectorAll('#netlens-canvas g.node.nl-vm').length >= 5", timeout=20000)
                self.page.wait_for_timeout(250)
                labels = [n['label'] for n in self.nodes()]
                self.assertIn('milan-web-01', labels)
                self.assertIn('9 VMs', labels)
                # The VMs are a row below the servers' (collapsed) group.
                pos = self.positions()
                group = next(n['id'] for n in self.nodes() if n['label'] == '12 servers')
                self.assertGreater(pos[self.node_id('milan-web-01')][1], pos[group][1])
                self.assert_no_box_overlaps()
                self.assert_text_inside_boxes()
                self.page.click('#netlens-vms')
                self.page.wait_for_timeout(1500)
                self.assertEqual(self.page.locator('#netlens-canvas g.node.nl-vm').count(), 0)

    def test_ip_switch_shows_addresses(self):
        self.require_site('milan-campus')
        self.open('site=milan-campus')
        self.page.click('#netlens-ips')
        self.page.wait_for_timeout(400)
        texts = self.page.evaluate(
            "[...document.querySelectorAll('#netlens-canvas g.node')].map(g => g.textContent)")
        self.assertTrue(any('10.99.0.' in t for t in texts), 'no management IP drawn')
        self.assert_no_box_overlaps()
        self.assert_text_inside_boxes()

    def test_text_inside_boxes_at_every_size(self):
        self.require_site('milan-campus')
        for w, h in ((1920, 1080), (1280, 720), (390, 844)):
            self.page.set_viewport_size({'width': w, 'height': h})
            self.open('site=milan-campus')
            self.assert_text_inside_boxes()
            self.page.click('#netlens-ips')
            self.page.wait_for_timeout(400)
            self.assert_text_inside_boxes()

    def test_visible_pills_do_not_overlap(self):
        for site in ('rome-dc', 'milan-campus'):
            self.require_site(site)
            self.open('site=' + site)
            overlaps = self.page.evaluate("""() => {
              const rs = [...document.querySelectorAll('g.nl-pill')]
                .filter(p => p.style.display !== 'none')
                .map(p => p.querySelector('rect').getBoundingClientRect());
              let n = 0;
              for (let i = 0; i < rs.length; i++) for (let j = i + 1; j < rs.length; j++) {
                const a = rs[i], b = rs[j];
                if (a.left < b.right - 1 && a.right > b.left + 1 && a.top < b.bottom - 1 && a.bottom > b.top + 1) n++;
              }
              return {n, total: rs.length};
            }""")
            self.assertGreater(overlaps['total'], 0)
            # Dense dual-homed fans may leave a couple of unavoidable touches.
            self.assertLessEqual(overlaps['n'], max(2, overlaps['total'] // 20),
                                 '%s: %d overlapping pills' % (site, overlaps['n']))

    def test_same_tier_nodes_share_a_row(self):
        self.require_site('milan-campus')
        self.open('site=milan-campus')
        pos = self.positions()
        ids = {n['label']: n['id'] for n in self.nodes()}
        core_a, core_b = pos[ids['milan-core-a']], pos[ids['milan-core-b']]
        dist_1, dist_2 = pos[ids['milan-dist-1']], pos[ids['milan-dist-2']]
        self.assertAlmostEqual(core_a[1], core_b[1], delta=1, msg='core switches are not on one row')
        self.assertAlmostEqual(dist_1[1], dist_2[1], delta=1, msg='distribution switches are not on one row')
        self.assertLess(core_a[1], dist_1[1], 'core must be above distribution')

    def test_parallel_links_do_not_overlap(self):
        self.require_site('milan-campus')
        self.open('site=milan-campus')
        ds = self.page.evaluate("""() => {
          const ids = NetLens.currentData.nodes.filter(n => n.label.startsWith('milan-dist-')).map(n => n.id);
          return NetLens.currentData.lines
            .filter(l => ids.includes(l.source) && ids.includes(l.target))
            .map(l => document.querySelector('path.nl-line[data-id="' + CSS.escape(l.id) + '"]').getAttribute('d'));
        }""")
        self.assertEqual(len(ds), 2)
        self.assertNotEqual(ds[0], ds[1], 'parallel cables are drawn on top of each other')


class VlanChipTest(BrowserTestCase):
    def test_chip_highlights_carriers_and_dims_the_rest(self):
        self.open()
        chip = self.click_chip(0)
        vid = chip.get_attribute('data-vid')
        state = self.page.evaluate("""() => {
          const lines = [...document.querySelectorAll('#netlens-canvas path.nl-line')];
          const chip = document.querySelector('#netlens-vlan-chips .nl-chip-on');
          return {selected: NetLens.state.selectedVlan,
                  chipColor: chip.style.borderColor,
                  strokes: lines.map(l => getComputedStyle(l).stroke),
                  widths: lines.map(l => +l.getAttribute('stroke-width')),
                  opacities: lines.map(l => +l.getAttribute('opacity')),
                  chipsOn: document.querySelectorAll('#netlens-vlan-chips .nl-chip-on').length};
        }""")
        self.assertEqual(state['selected'], 'vlan:' + vid)
        self.assertEqual(state['chipsOn'], 1)
        self.assertIn(state['chipColor'], state['strokes'], 'no link got the VLAN color')
        self.assertIn(0.15, state['opacities'], 'non-carrying links were not dimmed')
        self.assertTrue(all(w >= 3 for w, o in zip(state['widths'], state['opacities']) if o == 1))

        chip.click()  # same chip again clears
        self.page.wait_for_timeout(150)
        cleared = self.page.evaluate("""() => ({selected: NetLens.state.selectedVlan,
          all: [...document.querySelectorAll('#netlens-canvas path.nl-line')]
                 .every(l => +l.getAttribute('opacity') === 1)})""")
        self.assertIsNone(cleared['selected'])
        self.assertTrue(cleared['all'])

    def test_selection_persists_in_url_and_reload(self):
        self.open()
        self.click_chip(0)
        self.assertIn('vlan=', self.page.evaluate('location.search'))
        self.page.reload()
        self.page.wait_for_function(READY, timeout=20000)
        dimmed = self.page.evaluate("""() => [...document.querySelectorAll('#netlens-canvas path.nl-line')]
            .filter(l => +l.getAttribute('opacity') === 0.15).length""")
        self.assertGreaterEqual(dimmed, 1)


class DuplicateVlanChipTest(BrowserTestCase):
    """Two sites with their own VLAN 10 "users": two chips, each naming its
    site, and a click lights up that site's VLAN only."""

    def test_chip_per_site_selects_only_that_site(self):
        self.require_site('milan-campus')
        self.open('site=rome-dc&site=milan-campus')
        chips = self.page.locator('#netlens-vlan-chips .nl-chip', has_text='users')
        self.assertEqual(chips.count(), 2)
        self.assertEqual(sorted(chips.locator('.nl-chip-site').all_inner_texts()), ['Milan Campus', 'Rome DC'])
        chips.filter(has_text='Rome DC').click()
        self.page.wait_for_timeout(300)
        state = self.page.evaluate("""() => {
          const d = NetLens.currentData, site = {};
          d.nodes.forEach(n => site[n.id] = n.label.startsWith('milan-') ? 'milan' : 'rome');
          const lit = [...document.querySelectorAll('path.nl-line')]
            .filter(p => p.getAttribute('opacity') === '1' && p.getAttribute('stroke').startsWith('#'))
            .map(p => d.lines.find(l => l.id === p.dataset.id)).filter(Boolean);
          return {sites: [...new Set(lit.map(l => site[l.source]))],
                  on: [...document.querySelectorAll('#netlens-vlan-chips .nl-chip-on')].map(c => c.textContent)};
        }""")
        self.assertEqual(state['sites'], ['rome'])
        self.assertEqual(state['on'], ['10usersRome DC'])
        self.assertIn('vlan=vlan%3A10%40rome-dc', self.page.url)
        # The URL selects the same chip again after a reload.
        self.page.reload()
        self.page.wait_for_function(READY, timeout=20000)
        self.page.wait_for_timeout(300)
        self.assertEqual(self.page.evaluate(
            "[...document.querySelectorAll('#netlens-vlan-chips .nl-chip-on')].map(c => c.textContent)"),
            ['10usersRome DC'])


class DuplicateDeviceNameTest(BrowserTestCase):
    """rome-dc and milan-campus each have an ap-1 (sample data): with both
    sites drawn, each box shows its site under the name."""

    def test_same_name_boxes_show_their_site(self):
        self.require_site('milan-campus')
        self.open('site=rome-dc&site=milan-campus')
        details = self.page.evaluate("""() => [...document.querySelectorAll('g.node')]
          .filter(g => g.querySelector('.nl-node-label').textContent === 'ap-1')
          .map(g => (g.querySelector('.nl-node-detail') || {}).textContent).sort()""")
        self.assertEqual(details, ['Milan Campus', 'Rome DC'])
        self.assert_text_inside_boxes()


class TaggedUntaggedTest(BrowserTestCase):
    def test_trunks_are_hollow_untagged_links_solid(self):
        self.open()
        self.page.locator('#netlens-vlan-chips .nl-chip', has_text='users').first.click()
        self.page.wait_for_timeout(300)
        state = self.page.evaluate("""() => {
          const d = NetLens.currentData, lab = {};
          d.nodes.forEach(n => lab[n.id] = n.label);
          const name = id => {
            const l = d.lines.find(x => x.id === id);
            return l ? lab[l.source] + '-' + lab[l.target] : id;
          };
          return {hollow: [...document.querySelectorAll('path.nl-line-core')].map(p => name(p.dataset.id)).sort(),
                  legend: getComputedStyle(document.querySelector('.nl-legend .nl-legend-vlan')).visibility};
        }""")
        self.assertEqual(state['hollow'], ['core-1-acc-1', 'core-1-acc-2'])
        self.assertEqual(state['legend'], 'visible', 'tagged/untagged legend not shown')
        self.page.locator('#netlens-vlan-chips .nl-chip').first.click()   # All VLANs
        self.page.wait_for_timeout(300)
        self.assertEqual(self.page.evaluate("document.querySelectorAll('path.nl-line-core').length"), 0)
        self.assertEqual(self.page.evaluate(
            "getComputedStyle(document.querySelector('.nl-legend .nl-legend-vlan')).visibility"), 'hidden')


class TunnelTest(BrowserTestCase):
    """VPN tunnels: solid links in a halo with a pill (name, protocol below), the far end of
    a site-to-site VPN as an external box, a card, and an on/off switch."""

    def state(self):
        return self.page.evaluate("""() => ({
          lines: [...document.querySelectorAll('path.nl-line-tunnel')].map(p => p.dataset.id).sort(),
          solid: [...document.querySelectorAll('path.nl-line-tunnel')].every(p => !p.getAttribute('stroke-dasharray')),
          glows: [...document.querySelectorAll('path.nl-tunnel-glow')].map(p => p.dataset.id).sort(),
          ext: [...document.querySelectorAll('g.node.nl-external')].map(g => g.textContent),
          pills: [...document.querySelectorAll('g.nl-pill-tunnel')].map(g =>
            g.querySelector('.nl-pill-text').textContent + ' / ' + g.querySelector('.nl-pill-sub').textContent).sort(),
          twoLines: [...document.querySelectorAll('g.nl-pill-tunnel')]
            .filter(g => g.style.display !== 'none').every(g =>
            g.querySelector('.nl-pill-sub').getBBox().y > g.querySelector('.nl-pill-text').getBBox().y + 8),
          legend: getComputedStyle(document.querySelector('.nl-legend .nl-legend-tunnel')).visibility,
          switchShown: !document.getElementById('netlens-tunnels').closest('.form-check').hidden,
        })""")

    def test_tunnels_drawn_with_external_far_end(self):
        self.open()
        st = self.state()
        self.assertEqual(len(st['lines']), 2, st)
        self.assertTrue(st['solid'], 'tunnels must not be dashed: dashes mean "planned"')
        self.assertEqual(st['glows'], st['lines'], 'every tunnel needs its halo')
        self.assertEqual(st['pills'], ['rome-mgmt-gre / GRE', 'rome-milan / IPsec'])
        self.assertTrue(st['twoLines'], 'protocol is not on its own line under the name')
        self.assertEqual(len(st['ext']), 1)
        self.assertIn('milan-fw-1', st['ext'][0])
        self.assertTrue(st['switchShown'])
        self.assertEqual(st['legend'], 'visible')
        # The external box sits above the firewall it connects to.
        pos = self.positions()
        ext_id = self.page.evaluate("document.querySelector('g.node.nl-external').dataset.id")
        self.assertLess(pos[ext_id][1], pos[self.node_id('fw-1')][1])

    def test_tunnel_card(self):
        self.open()
        self.page.locator('g.nl-pill-tunnel', has_text='rome-milan').click()
        pop = self.page.locator('#netlens-pop')
        pop.wait_for(state='visible')
        self.assertIn('rome-milan', pop.inner_text())
        self.assertIn('198.51.100.1/24', pop.inner_text())
        self.assertIn('site-to-site', pop.inner_text())

    def test_switch_hides_tunnels_and_keeps_positions(self):
        self.open()
        before = self.positions()
        self.page.click('label[for=netlens-tunnels]')
        self.page.wait_for_timeout(300)
        st = self.state()
        self.assertEqual((st['lines'], st['ext'], st['pills'], st['legend']), ([], [], [], 'hidden'))
        self.page.click('label[for=netlens-tunnels]')
        self.page.wait_for_timeout(300)
        self.assertEqual(len(self.state()['lines']), 2)
        self.assertEqual(self.positions(), before)


CROSSINGS_JS = """() => {
  const lines = [...document.querySelectorAll('#netlens-canvas path.nl-line')].map(p => {
    const n = p.getTotalLength(), k = Math.max(2, Math.ceil(n / 25)), pts = [];
    for (let i = 0; i <= k; i++) { const q = p.getPointAtLength(n * i / k); pts.push([q.x, q.y]); }
    return pts;
  });
  const turn = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
  const hit = (a, b, c, d) => turn(a, b, c) * turn(a, b, d) < 0 && turn(c, d, a) * turn(c, d, b) < 0;
  let n = 0;
  for (let i = 0; i < lines.length; i++) for (let j = i + 1; j < lines.length; j++) {
    const A = lines[i], B = lines[j];
    if (A.some((p, x) => x && B.some((q, y) => y && hit(A[x - 1], p, B[y - 1], q)))) n++;
  }
  return n;
}"""


class RowOrderTest(BrowserTestCase):
    """Reported on a real network with many WireGuard peers: the boxes of a row were
    ordered without the tunnels, so most tunnels crossed the whole drawing (129
    crossings there). The order now counts every line as drawn, tunnels included."""

    def test_milan_with_branches_has_few_crossings(self):
        self.require_site('milan-campus')
        self.open('site=milan-campus&site=naples-branch&site=turin-branch')
        if not any(n['label'] == 'milan-laptop-01' for n in self.nodes()):
            _unavailable('milan-remote-access not loaded (manage.py netlens_load_sample --campus)')
        crossings = self.page.evaluate(CROSSINGS_JS)
        # 49 before the fix, 19 after.
        self.assertLessEqual(crossings, 25)

    def test_tunnel_peers_without_cable_sit_under_their_hub(self):
        self.require_site('milan-campus')
        self.open('site=milan-campus')
        if not any(n['label'] == 'milan-laptop-01' for n in self.nodes()):
            _unavailable('milan-remote-access not loaded (manage.py netlens_load_sample --campus)')
        pos = self.positions()
        hub = pos[self.node_id('milan-edge-rtr')]
        laptops = {self.node_id('milan-laptop-0%d' % n) for n in (1, 2, 3)}
        row_y = pos[next(iter(laptops))][1]
        row = [nid for nid, p in pos.items() if abs(p[1] - row_y) < 2]
        nearest = sorted(row, key=lambda nid: abs(pos[nid][0] - hub[0]))[:3]
        self.assertEqual(set(nearest), laptops)


class PopoverTest(BrowserTestCase):
    def test_node_click_opens_floating_card(self):
        self.open()
        self.assertEqual(self.page.evaluate("document.querySelectorAll('.offcanvas').length"), 0)
        node = self.node_id('core-1')
        x, y = self.node_center(node)
        self.page.mouse.click(x, y)
        self.page.wait_for_timeout(150)
        state = self.page.evaluate("""() => {
          const pop = document.getElementById('netlens-pop');
          const wrap = document.querySelector('.nl-wrap').getBoundingClientRect();
          const r = pop.getBoundingClientRect();
          return {hidden: pop.hidden, width: r.width, position: getComputedStyle(pop).position,
                  inside: r.left >= wrap.left && r.right <= wrap.right &&
                          r.top >= wrap.top && r.bottom <= wrap.bottom + 1,
                  title: document.getElementById('netlens-pop-title').textContent,
                  status: document.getElementById('netlens-pop-status').textContent,
                  text: pop.textContent,
                  selected: !!document.querySelector('g.node.nl-selected')};
        }""")
        self.assertFalse(state['hidden'])
        self.assertEqual(state['width'], 320)
        self.assertEqual(state['position'], 'absolute')
        self.assertTrue(state['inside'], 'popover leaks out of the canvas')
        self.assertEqual(state['title'], 'core-1')
        self.assertEqual(state['status'], 'Active')
        self.assertIn('acc-2 Te1/1', state['text'], 'interface peers missing from the card')
        self.assertTrue(state['selected'], 'clicked node is not highlighted')

        self.page.keyboard.press('Escape')
        self.page.wait_for_timeout(100)
        self.assertTrue(self.page.evaluate("document.getElementById('netlens-pop').hidden"))
        self.assertFalse(self.page.evaluate("!!document.querySelector('g.node.nl-selected')"),
                         'selection stayed after closing the card')

    def test_line_click_opens_link_card(self):
        self.open()
        point = self.page.evaluate("""() => {
          const l = NetLens.currentData.lines.find(l => l.kind === 'lag');
          const path = document.querySelector('path.nl-line-hit[data-id="' + CSS.escape(l.id) + '"]')
                    || document.querySelector('path.nl-line[data-id="' + CSS.escape(l.id) + '"]');
          const p = path.getPointAtLength(path.getTotalLength() * 0.3);
          const m = path.getScreenCTM();
          return {x: m.a * p.x + m.c * p.y + m.e, y: m.b * p.x + m.d * p.y + m.f};
        }""")
        self.page.mouse.click(point['x'], point['y'])
        self.page.wait_for_timeout(150)
        text = self.page.evaluate("document.getElementById('netlens-pop').textContent")
        self.assertIn('A side', text)
        self.assertIn('Carries', text)
        self.assertIn('VLAN 30 only on core-1 Po1', text)

    def test_group_click_expands_and_collapse_restores(self):
        self.open()
        before = len(self.nodes())
        self.page.click('#netlens-canvas g.node.nl-group')
        self.page.wait_for_timeout(150)
        expanded = len(self.nodes())
        self.assertGreater(expanded, before)
        self.assertTrue(self.page.is_visible('#netlens-collapse-groups'))
        self.page.click('#netlens-collapse-groups')
        self.page.wait_for_timeout(150)
        self.assertEqual(len(self.nodes()), before)
        self.assertFalse(self.page.is_visible('#netlens-collapse-groups'))


class FiltersTest(BrowserTestCase):
    def test_without_scope_the_filters_tab_opens_with_a_hint(self):
        self.open('', wait=False)
        self.page.wait_for_timeout(500)
        active = self.page.evaluate(
            "document.querySelector('#netlens-tabs [data-nl-tab].active').getAttribute('data-nl-tab')")
        self.assertEqual(active, 'filters')
        self.page.click('#netlens-tab-drawing')
        self.assertTrue(self.page.is_visible('#netlens-canvas .nl-message'))

    def test_a_link_with_a_scope_opens_on_the_drawing(self):
        self.open()
        active = self.page.evaluate(
            "document.querySelector('#netlens-tabs [data-nl-tab].active').getAttribute('data-nl-tab')")
        self.assertEqual(active, 'drawing')

    def test_apply_keeps_url_filters_and_jumps_to_drawing(self):
        self.open()
        self.page.click('#netlens-tab-filters')
        self.page.fill('#netlens-filter-form input[name="q"]', 'core-1')
        self.page.click('#netlens-apply')
        self.page.wait_for_function(READY, timeout=20000)
        search = self.page.evaluate('location.search')
        self.assertIn('site=rome-dc', search)
        self.assertIn('q=core-1', search)
        active = self.page.evaluate(
            "document.querySelector('#netlens-tabs [data-nl-tab].active').getAttribute('data-nl-tab')")
        self.assertEqual(active, 'drawing')

    def test_unchecked_option_is_sent_and_honoured(self):
        # Unchecked boxes used to be dropped from the URL, so the server fell
        # back to the default (on) and end devices could never be hidden.
        self.open()
        self.assertIn('ap-1', [n['label'] for n in self.nodes()])
        self.page.click('#netlens-tab-filters')
        box = self.page.locator('#netlens-filter-form input[type="checkbox"][name="show_end_devices"]')
        if box.is_checked():
            box.uncheck()
        self.page.click('#netlens-apply')
        self.page.wait_for_timeout(300)
        self.page.wait_for_function(READY, timeout=20000)
        self.assertIn('show_end_devices=0', self.page.evaluate('location.search'))
        labels = [n['label'] for n in self.nodes()]
        self.assertNotIn('ap-1', labels, 'end devices still drawn with the option off')
        self.assertIn('core-1', labels)


class SavedPositionsTest(BrowserTestCase):
    def tearDown(self):
        # Leave the dev user as we found it.
        token = self.page.evaluate('window.CSRF_TOKEN')
        headers = {'X-CSRFToken': token, 'Content-Type': 'application/json'}
        self.page.request.delete(BASE_URL + '/api/plugins/netlens/layouts/physical/', headers=headers)
        self.page.request.put(BASE_URL + '/api/plugins/netlens/preferences/', headers=headers,
                              data=json.dumps({'save_positions': False}))
        super().tearDown()

    def test_positions_survive_reload_and_reset_restores_layout(self):
        self.open()
        node = self.node_id('fw-1')
        auto = self.positions()[node]
        self.page.click('#netlens-layout-menu')
        self.page.click('label[for="netlens-save-positions"]')
        self.page.keyboard.press('Escape')
        self.drag(node, -140, 80)
        moved = self.positions()[node]
        self.page.wait_for_timeout(1500)  # debounced save
        self.page.reload()
        self.page.wait_for_function(READY, timeout=20000)
        self.assertTrue(self.page.evaluate("document.getElementById('netlens-save-positions').checked"),
                        'the Save positions preference was not remembered')
        again = self.positions()[node]
        self.assertAlmostEqual(again[0], moved[0], delta=0.5)
        self.assertAlmostEqual(again[1], moved[1], delta=0.5)

        self.page.click('#netlens-layout-menu')
        self.page.click('#netlens-reset-positions')
        self.page.wait_for_timeout(800)
        reset = self.positions()[node]
        self.assertAlmostEqual(reset[0], auto[0], delta=0.5)
        self.assertAlmostEqual(reset[1], auto[1], delta=0.5)
        saved = self.page.request.get(BASE_URL + '/api/plugins/netlens/layouts/physical/').json()
        self.assertEqual(saved['positions'], {})


class ZoomTest(BrowserTestCase):
    def scale(self):
        return self.page.evaluate("() => d3.zoomTransform(document.querySelector('#netlens-canvas svg')).k")

    def test_zoom_buttons_and_fit(self):
        self.open()
        k0 = self.scale()
        self.assertLessEqual(k0, 1.25 + 1e-6, 'small drawings must not be blown up')
        self.page.click('#netlens-zoom-in')
        self.page.wait_for_timeout(350)
        self.assertGreater(self.scale(), k0 * 1.2)
        self.page.click('#netlens-fit')
        self.page.wait_for_timeout(450)
        self.assertAlmostEqual(self.scale(), k0, places=3)
        inside = self.page.evaluate("""() => {
          const c = document.querySelector('#netlens-canvas svg').getBoundingClientRect();
          return [...document.querySelectorAll('#netlens-canvas g.node rect')].every(r => {
            const b = r.getBoundingClientRect();
            return b.left >= c.left - 1 && b.right <= c.right + 1 && b.top >= c.top - 1 && b.bottom <= c.bottom + 1;
          });
        }""")
        self.assertTrue(inside, 'Fit does not show every node')


class FindingsTest(BrowserTestCase):
    def test_finding_click_shows_the_object(self):
        self.open()
        self.page.click('#netlens-findings')
        self.page.wait_for_timeout(150)
        items = self.page.query_selector_all('#netlens-pop .nl-finding')
        self.assertGreater(len(items), 0)
        group = self.page.locator('#netlens-pop details.nl-finding-group',
                                  has_text='Native VLAN 10 on core-1 Te1/3').first
        if not group.evaluate('d => d.open'):
            group.locator('summary').click()
        target = group.locator('.nl-finding', has_text='Native VLAN 10 on core-1 Te1/3')
        target.first.click()
        self.page.wait_for_timeout(500)
        title = self.page.evaluate("document.getElementById('netlens-pop-title').textContent")
        self.assertTrue(title.startswith('Cable'), 'finding did not open the cable card: %r' % title)


class FindDeviceTest(BrowserTestCase):
    def test_find_expands_group_and_opens_the_card(self):
        self.open()
        self.assertNotIn('srv-3', [n['label'] for n in self.nodes()])  # inside a collapsed group
        self.page.fill('#netlens-find', 'srv-3')
        self.page.keyboard.press('Enter')
        self.page.wait_for_timeout(500)
        self.assertIn('srv-3', [n['label'] for n in self.nodes()])
        self.assertEqual(self.page.evaluate("document.getElementById('netlens-pop-title').textContent"), 'srv-3')
        self.assertTrue(self.page.is_visible('#netlens-collapse-groups'))


class ExportTest(BrowserTestCase):
    def test_svg_export_contains_the_whole_drawing(self):
        self.open()
        self.page.click('#netlens-zoom-in')  # export must not depend on zoom
        self.page.wait_for_timeout(300)
        self.page.click('#netlens-export-menu')
        with self.page.expect_download() as info:
            self.page.click('#netlens-export-svg')
        path = info.value.path()
        with open(path, encoding='utf-8') as fh:
            svg = fh.read()
        self.assertIn('<svg', svg)
        self.assertEqual(svg.count('class="node nl-node'), len(self.nodes()))
        self.assertNotIn('nl-line-hit', svg)


class DarkThemeTest(BrowserTestCase):
    def test_dark_theme_uses_dark_boxes(self):
        self.page.goto(BASE_URL + '/login/')
        self.page.evaluate("localStorage.setItem('netbox-color-mode', 'dark')")
        self.open()
        theme = self.page.evaluate("document.documentElement.getAttribute('data-bs-theme')")
        if theme != 'dark':
            self.skipTest('NetBox did not switch to the dark theme')
        fill = self.page.evaluate("""() => getComputedStyle(
            document.querySelector('#netlens-canvas g.nl-kind-0 rect')).fill""")
        self.assertEqual(fill, 'rgb(46, 40, 112)')


class ResponsiveTest(BrowserTestCase):
    SIZES = [(390, 844), (768, 1024), (1280, 720), (1920, 1080)]

    def test_every_screen_size(self):
        for width, height in self.SIZES:
            with self.subTest(size='%dx%d' % (width, height)):
                self.page.set_viewport_size({'width': width, 'height': height})
                self.open()
                state = self.page.evaluate("""() => {
                  const canvas = document.getElementById('netlens-canvas').getBoundingClientRect();
                  const ids = ['netlens-findings', 'netlens-layout-menu', 'netlens-export-menu', 'netlens-fit'];
                  const controls = ids.map(id => document.getElementById(id).getBoundingClientRect())
                    .filter(r => r.width > 0);
                  return {
                    overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                    overflowY: document.documentElement.scrollHeight - innerHeight,
                    canvasH: canvas.height, canvasW: canvas.width,
                    controlsInside: controls.every(r => r.right <= innerWidth + 1 && r.left >= -1),
                    nodes: document.querySelectorAll('#netlens-canvas g.node').length,
                  };
                }""")
                self.assertLessEqual(state['overflowX'], 1, 'page scrolls sideways')
                # The canvas fills the window without a page scrollbar (unless
                # the screen is too short for the 360px minimum).
                if state['canvasH'] > 361:
                    self.assertLessEqual(state['overflowY'], 1, 'page has a vertical scrollbar')
                self.assertGreaterEqual(state['canvasH'], 359)
                self.assertTrue(state['controlsInside'], 'toolbar controls off screen')
                self.assertGreater(state['nodes'], 0)
                # a node card fits on screen
                node = self.node_id('core-1')
                x, y = self.node_center(node)
                if 0 < x < width and 0 < y < height:
                    self.page.mouse.click(x, y)
                    self.page.wait_for_timeout(150)
                    r = self.page.evaluate(
                        "(() => { const r = document.getElementById('netlens-pop').getBoundingClientRect();"
                        " return [r.left, r.right]; })()")
                    self.assertGreaterEqual(r[0], 0)
                    self.assertLessEqual(r[1], width)
