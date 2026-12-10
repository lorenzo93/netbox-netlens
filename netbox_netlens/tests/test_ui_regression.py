"""Regression tests for UI problems reported by the user.

Each test pins one reported bug so it cannot silently come back:

1. Links must terminate at the node **box**, not at the icon/image.
2. Filters live in their own tab; pressing "Apply" must jump to the drawing tab.
3. Interface-name labels on links must follow a dragged node.
4. Clicking a node/line must open the small tooltip-style popover (`.nl-pop`),
   not a sidebar (offcanvas).

The tests drive a real headless browser via Playwright against the dev server;
they are skipped automatically when it is not reachable.
"""
import os
import unittest

from django.contrib.auth import get_user_model
from django.test import TestCase

from netbox_netlens.tests.sample import build_sample_network

# Where the dev server lives (override with NETLENS_BASE_URL).
BASE_URL = os.environ.get('NETLENS_BASE_URL', 'http://127.0.0.1:8000')
USERNAME = os.environ.get('NETLENS_USER', 'probe12')
PASSWORD = os.environ.get('NETLENS_PASSWORD', 'admin')

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

# Django's async guard (django.utils.asyncio.async_unsafe) raises
# SynchronousOnlyOperation whenever sync DB access happens with an asyncio event
# loop running in the thread. Playwright's sync API runs on greenlets, which
# counts as a running loop, so the tests set DJANGO_ALLOW_ASYNC_UNSAFE — the
# documented escape hatch the guard itself checks.


def _server_reachable():
    try:
        import urllib.request
        urllib.request.urlopen(BASE_URL + '/login/', timeout=2)
        return True
    except Exception:
        return False


def _browser_page():
    """Log in and return (playwright, browser, page) on the topology view."""
    pw = sync_playwright().start()
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={'width': 1600, 'height': 1000})
    page.goto(BASE_URL + '/login/?next=/plugins/netlens/')
    page.fill('input[name="username"]', USERNAME)
    page.fill('input[name="password"]', PASSWORD)
    page.click('button[type="submit"]')
    page.wait_for_load_state('networkidle')
    page.goto(BASE_URL + '/plugins/netlens/?site=rome-dc')
    page.click('#netlens-tab-drawing')
    page.wait_for_selector('#netlens-canvas svg g.node', state='attached', timeout=20000)
    page.wait_for_timeout(300)
    return pw, browser, page


def _seed_sample_network():
    """Create the sample network in the test database (idempotent)."""
    user = get_user_model().objects.create_user(username='ui-viewer', password='pass')
    user.is_superuser = True
    user.save()
    build_sample_network()


def _async_unsafe(enabled):
    """Set/unset the documented Django escape hatch for sync DB access under
    an asyncio loop (Playwright's sync API runs on greenlets)."""
    if enabled:
        os.environ['DJANGO_ALLOW_ASYNC_UNSAFE'] = 'true'
    else:
        os.environ.pop('DJANGO_ALLOW_ASYNC_UNSAFE', None)


class BrowserUITestCase(TestCase):
    """Base for the Playwright-driven DOM regression tests."""

    databases = {'default'}

    def setUp(self):
        # Must be set before any DB access: Playwright's sync API runs an
        # asyncio loop in this thread and Django's async guard would otherwise
        # raise SynchronousOnlyOperation on the transaction wrapper.
        _async_unsafe(True)
        super().setUp()

    @classmethod
    def setUpClass(cls):
        _async_unsafe(True)
        super().setUpClass()
        if not _server_reachable():
            raise unittest.SkipTest('dev server not reachable at %s' % BASE_URL)
        _seed_sample_network()
        cls.pw, cls.browser, cls.page = _browser_page()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.pw.stop()
        except Exception:
            pass
        super().tearDownClass()


class LineTerminatesAtBoxTest(BrowserUITestCase):
    """Reported bug: links started from the image instead of the box border."""

    def test_line_ends_on_box_border_not_at_center(self):
        page = self.page
        # For every visible line, at least one endpoint must sit on the border
        # of its endpoint node boxes (not at the node center / icon).
        result = page.evaluate("""(() => {
          const nodes = [...document.querySelectorAll('#netlens-canvas svg g.node')]
            .map(g => { const t = g.getAttribute('transform') || '';
                        const m = t.match(/translate\\(([-\\d.]+)[, ]+([-\\d.]+)\\)/);
                        const r = g.querySelector('rect');
                        return m && r ? {x: +m[1], y: +m[2], w: +r.getAttribute('width'),
                                         h: +r.getAttribute('height')} : null; })
            .filter(Boolean);
          const lines = [...document.querySelectorAll('#netlens-canvas svg line.nl-line')]
            .map(l => [+l.getAttribute('x1'), +l.getAttribute('y1'),
                       +l.getAttribute('x2'), +l.getAttribute('y2')]);
          function onBorder(pt, box) {
            const x = pt[0], y = pt[1];
            const left = Math.abs(x - box.x) < 0.5, right = Math.abs(x - (box.x + box.w)) < 0.5;
            const top = Math.abs(y - box.y) < 0.5, bottom = Math.abs(y - (box.y + box.h)) < 0.5;
            const withinX = x >= box.x - 0.5 && x <= box.x + box.w + 0.5;
            const withinY = y >= box.y - 0.5 && y <= box.y + box.h + 0.5;
            return (left || right ? withinY : false) || (top || bottom ? withinX : false);
          }
          // A line endpoint that is exactly at a node center means the old
          // center-anchored geometry is back.
          function atCenter(pt) {
            return nodes.some(box => Math.abs(pt[0] - (box.x + box.w / 2)) < 0.5 &&
                                     Math.abs(pt[1] - (box.y + box.h / 2)) < 0.5);
          }
          let centerAnchored = 0, borderAnchored = 0;
          for (const line of lines) {
            if (atCenter([line[0], line[1]]) || atCenter([line[2], line[3]])) {
              centerAnchored += 1;
            } else if (nodes.some(box => onBorder([line[0], line[1]], box)) ||
                       nodes.some(box => onBorder([line[2], line[3]], box))) {
              borderAnchored += 1;
            }
          }
          return {lines: lines.length, centerAnchored, borderAnchored};
        })()""")
        self.assertGreater(result['lines'], 0, 'expected rendered lines')
        self.assertEqual(result['centerAnchored'], 0,
                         'line endpoints are anchored at node centers (image geometry regressed)')
        self.assertGreaterEqual(result['borderAnchored'], result['lines'] - 1,
                                'lines should terminate at node box borders')


class FiltersTabTest(BrowserUITestCase):
    """Reported bug: filters had to be a separate tab and Apply must jump to drawing."""

    def test_filters_in_own_tab_and_apply_opens_drawing(self):
        page = self.page
        # Reload with filters as the default tab.
        page.goto(BASE_URL + '/plugins/netlens/?site=rome-dc')
        page.wait_for_timeout(800)
        active_tab = page.evaluate(
            "document.querySelector('#netlens-tabs [data-nl-tab].active').getAttribute('data-nl-tab')")
        self.assertEqual(active_tab, 'filters', 'filters must be the default tab')
        # The drawing pane is hidden while filters are shown.
        drawing_shown = page.evaluate(
            "document.getElementById('netlens-pane-drawing').classList.contains('active')")
        self.assertFalse(drawing_shown)
        # Pressing Apply must switch to the drawing tab and render the graph.
        page.click('#netlens-apply')
        page.wait_for_selector('#netlens-canvas svg g.node', state='attached', timeout=20000)
        active_tab = page.evaluate(
            "document.querySelector('#netlens-tabs [data-nl-tab].active').getAttribute('data-nl-tab')")
        self.assertEqual(active_tab, 'drawing', 'Apply must jump to the drawing tab')
        # Regression (found via these tests): the client-side URL rebuild used
        # to drop the `site` filter that was not a form field, leaving an
        # empty scope. Apply must keep rendering the graph.
        self.assertGreater(page.evaluate(
            "document.querySelectorAll('#netlens-canvas svg g.node').length"), 0)
        search = page.evaluate("window.location.search")
        self.assertIn('site=rome-dc', search,
                         'Apply dropped the site filter from the URL: ' + search)

    def test_apply_after_narrowing_keeps_other_filters(self):
        # Narrowing with a device search must not wipe the other URL filters;
        # the rebuilt URL keeps both (regression of the client-side URL rebuild).
        page = self.page
        page.goto(BASE_URL + '/plugins/netlens/?site=rome-dc')
        page.wait_for_timeout(800)
        page.click('#netlens-tab-filters')
        page.wait_for_timeout(300)
        page.evaluate("document.querySelector('#netlens-filter-form input[name=\"q\"]').value='core-1'")
        page.click('#netlens-apply')
        page.wait_for_timeout(1500)
        search = page.evaluate("window.location.search")
        self.assertIn('site=rome-dc', search)
        self.assertIn('q=core-1', search)


class LineLabelsFollowDragTest(BrowserUITestCase):
    """Reported bug: dragging a node left its interface labels behind."""

    def test_dragging_node_moves_attached_line_labels(self):
        page = self.page
        before = page.evaluate("""[...document.querySelectorAll('.nl-pill text')]
            .map(t => [t.textContent, +t.getAttribute('x'), +t.getAttribute('y')])""")
        self.assertGreater(len(before), 0, 'expected interface labels')

        # Drag the first device node (has an in-box label) well away.
        node = page.query_selector('#netlens-canvas svg g.node:has(.nl-node-label)')
        box = node.bounding_box()
        cx, cy = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
        page.mouse.move(cx, cy)
        page.mouse.down()
        page.mouse.move(cx + 200, cy + 100, steps=8)
        page.mouse.up()
        page.wait_for_timeout(300)

        after = page.evaluate("""[...document.querySelectorAll('.nl-pill text')]
            .map(t => [t.textContent, +t.getAttribute('x'), +t.getAttribute('y')])""")
        self.assertEqual(len(before), len(after))
        moved = [a for a, b in zip(before, after) if a[1] != b[1] or a[2] != b[2]]
        self.assertGreaterEqual(len(moved), 1,
                                'no interface label moved when its node was dragged')
        # Every label that moved must still sit on its line: distance to the
        # nearest visible line segment stays tiny.
        worst = page.evaluate("""(() => {
          const lines = [...document.querySelectorAll('#netlens-canvas svg line.nl-line')]
            .map(l => [+l.getAttribute('x1'), +l.getAttribute('y1'),
                       +l.getAttribute('x2'), +l.getAttribute('y2')]);
          function dist(px, py, x1, y1, x2, y2) {
            const dx = x2 - x1, dy = y2 - y1;
            const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy || 1)));
            return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
          }
          let worst = 0;
          for (const t of document.querySelectorAll('.nl-pill text')) {
            const x = +t.getAttribute('x'), y = +t.getAttribute('y');
            worst = Math.max(worst, Math.min(...lines.map(l => dist(x, y, l[0], l[1], l[2], l[3]))));
          }
          return worst;
        })()""")
        self.assertLess(worst, 20, 'a line label drifted off its line after the drag')


class VlanChipHighlightTest(BrowserUITestCase):
    """Reported bug: VLAN chips did nothing in the single visualization —
    clicking a chip must highlight the links carrying that VLAN and dim the
    rest (prototype rPhys semantics), on ONE canvas (no bar diagram)."""

    def setUp(self):
        super().setUp()
        # The chip state is page-local; start each test from a clean page so
        # the selection cannot leak between tests.
        self.page.goto(BASE_URL + '/plugins/netlens/?site=rome-dc')
        self.page.click('#netlens-tab-drawing')
        self.page.wait_for_selector('#netlens-canvas svg g.node', state='attached', timeout=20000)
        self.page.wait_for_timeout(300)

    def test_chip_click_highlights_carried_links_and_dims_the_rest(self):
        page = self.page
        chips = page.query_selector_all('#netlens-vlan-chips .nl-chip')
        self.assertGreaterEqual(len(chips), 2,
                                'expected an All-VLANs chip plus per-VLAN chips')
        # No Physical/Logical bar diagram anywhere in the UI.
        self.assertEqual(page.evaluate(
            "document.querySelectorAll('#netlens-canvas svg g.bar').length"), 0,
            'the logical bar diagram is back in the UI')

        # Pick the first per-VLAN chip and read its VID.
        chip = None
        vid = None
        for c in chips:
            v = c.get_attribute('data-vid')
            if v:
                chip = c
                vid = v
                break
        self.assertIsNotNone(chip, 'expected per-VLAN chips with data-vid')

        chip.click()
        page.wait_for_timeout(300)
        # The chip carries the VLAN's color in its border; the carried lines
        # must be painted with exactly that color.
        chip_color = chip.evaluate('el => getComputedStyle(el).borderColor')
        state = page.evaluate("""([chipColor]) => {
          const lines = [...document.querySelectorAll('#netlens-canvas svg line.nl-line')];
          const selected = window.NetLens.state.selectedVlan;
          let paintedWithVlanColor = 0;
          lines.forEach(l => {
            if (getComputedStyle(l).stroke === chipColor) { paintedWithVlanColor += 1; }
          });
          const widths = lines.map(l => +l.getAttribute('stroke-width'));
          const opacities = lines.map(l => +l.getAttribute('opacity'));
          const chipOn = [...document.querySelectorAll('#netlens-vlan-chips .nl-chip')]
            .filter(c => c.classList.contains('nl-chip-on')).length;
          return {selected, paintedWithVlanColor, widths, opacities, chipOn,
                  lines: lines.length};
        }""", [chip_color])
        self.assertEqual(state['selected'], 'vlan:' + vid)
        self.assertEqual(state['lines'], len(state['opacities']))
        # The selected chip is highlighted...
        self.assertEqual(state['chipOn'], 1)
        # ...carried lines are painted with the VLAN color...
        self.assertGreater(state['paintedWithVlanColor'], 0,
                           'no line got the VLAN color when its chip was clicked')
        # ...non-carrying lines are dimmed to 0.15...
        self.assertTrue(any(o == 0.15 for o in state['opacities']),
                        'non-carrying lines were not dimmed')
        # ...and carried lines are at least 3px wide.
        self.assertTrue(all(w >= 3 for w, o in zip(state['widths'], state['opacities'])
                            if o == 1), 'highlighted line is thinner than 3px')

        # Clicking the same chip again clears the selection.
        chip.click()
        page.wait_for_timeout(300)
        cleared = page.evaluate("""(() => {
          const opacities = [...document.querySelectorAll('#netlens-canvas svg line.nl-line')]
            .map(l => +l.getAttribute('opacity'));
          return {selected: window.NetLens.state.selectedVlan,
                  allVisible: opacities.every(o => o === 1)};
        })()""")
        self.assertIsNone(cleared['selected'])
        self.assertTrue(cleared['allVisible'], 'lines stayed dimmed after deselecting')

    def test_chip_selection_persists_in_url_and_reload(self):
        page = self.page
        chips = page.query_selector_all('#netlens-vlan-chips .nl-chip')
        chip = next((c for c in chips if c.get_attribute('data-vid')), None)
        self.assertIsNotNone(chip)
        chip.click()
        page.wait_for_timeout(200)
        self.assertIn('vlan=', page.evaluate('window.location.search'))
        page.reload()
        page.wait_for_selector('#netlens-canvas svg g.node', state='attached', timeout=20000)
        page.click('#netlens-tab-drawing')
        page.wait_for_selector('#netlens-canvas svg line.nl-line', state='attached', timeout=20000)
        page.wait_for_timeout(300)
        dimmed = page.evaluate("""[...document.querySelectorAll('#netlens-canvas svg line.nl-line')]
            .filter(l => +l.getAttribute('opacity') === 0.15).length""")
        self.assertGreaterEqual(dimmed, 1,
                                'VLAN selection from the URL did not re-apply after reload')


class PopoverTooltipTest(BrowserUITestCase):
    """Reported bug: details opened in a sidebar instead of a tooltip."""

    def test_node_click_opens_popover_not_sidebar(self):
        page = self.page
        # No offcanvas sidebar may exist in the topology view at all.
        self.assertEqual(page.evaluate(
            "document.querySelectorAll('.offcanvas').length"), 0,
            'a sidebar (offcanvas) is back in the topology view')

        page.click('#netlens-canvas svg g.node')
        page.wait_for_timeout(200)
        state = page.evaluate("""(() => {
          const pop = document.getElementById('netlens-pop');
          const r = pop.getBoundingClientRect();
          const cs = getComputedStyle(pop);
          return {hidden: pop.hidden, width: r.width, position: cs.position};
        })()""")
        self.assertFalse(state['hidden'], 'popover did not open on node click')
        self.assertEqual(state['width'], 320, 'popover must be the prototype 320px card')
        self.assertEqual(state['position'], 'absolute', 'popover must float over the canvas')

        # Closing via the X button hides it again.
        page.click('#netlens-pop-close')
        page.wait_for_timeout(200)
        self.assertTrue(page.evaluate("document.getElementById('netlens-pop').hidden"))

        # Clicking a line opens the popover too. A line's bounding-box center
        # can land on empty canvas (diagonal lines), so click a point that is
        # guaranteed on the segment: the midpoint of its two endpoints.
        line = page.query_selector('#netlens-canvas svg line.nl-line')
        point = page.evaluate("""(() => {
          const l = document.querySelector('#netlens-canvas svg line.nl-line');
          const x1 = +l.getAttribute('x1'), y1 = +l.getAttribute('y1');
          const x2 = +l.getAttribute('x2'), y2 = +l.getAttribute('y2');
          const svg = l.ownerSVGElement;
          const vb = svg.viewBox.baseVal;
          const r = svg.getBoundingClientRect();
          // SVG user units -> screen px (viewBox fit preserves aspect).
          const scale = Math.min(r.width / vb.width, r.height / vb.height);
          const ox = r.left + (r.width - vb.width * scale) / 2 - vb.x * scale;
          const oy = r.top + (r.height - vb.height * scale) / 2 - vb.y * scale;
          return {x: ox + (x1 + x2) / 2 * scale, y: oy + (y1 + y2) / 2 * scale};
        })()""")
        page.mouse.click(point['x'], point['y'])
        page.wait_for_timeout(200)
        self.assertFalse(page.evaluate("document.getElementById('netlens-pop').hidden"),
                         'popover did not open on line click')