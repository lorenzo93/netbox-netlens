#!/usr/bin/env python3
"""Headless screenshot of a NetLens page (IMPLEMENTATION.md §11).

Usage: dev/screenshot.py <url> <out.png> [username] [password]

Logs in at /login/, opens the URL, waits for `#netlens-canvas svg g.node`,
saves a full-page screenshot, prints browser console errors and exits 1 if
there are any.
"""
import os
import sys

from playwright.sync_api import sync_playwright


def main():
    if len(sys.argv) < 3:
        sys.exit('usage: screenshot.py <url> <out.png> [username] [password]')
    url, out = sys.argv[1], sys.argv[2]
    username = sys.argv[3] if len(sys.argv) > 3 else 'admin'
    password = sys.argv[4] if len(sys.argv) > 4 else 'admin'

    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={'width': 1600, 'height': 1000})
        page.on('console', lambda msg: errors.append(msg.text) if msg.type == 'error' else None)
        page.on('pageerror', lambda err: errors.append(str(err)))

        page.goto(url.replace('127.0.0.1', '127.0.0.1') + '/login/' if '/login' not in url else url)
        if '/login' in page.url:
            page.fill('input[name="username"]', username)
            page.fill('input[name="password"]', password)
            page.click('button[type="submit"]')
            page.wait_for_load_state('networkidle')
            page.goto(url)
        page.wait_for_selector('#netlens-canvas svg g.node', timeout=15000)
        page.wait_for_timeout(1500)
        page.screenshot(path=out, full_page=True)
        browser.close()

    if errors:
        print('CONSOLE ERRORS:')
        for err in errors:
            print(' ', err)
        sys.exit(1)
    print(f'saved {out}')


if __name__ == '__main__':
    main()