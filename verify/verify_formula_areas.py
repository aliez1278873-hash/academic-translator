"""Verify retired editor and compatibility with saved formula-area notes."""
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from verify_desktop_redesign import CHROME, URL
from verify_packaged_reading import open_reader
from verify_reader_retained import (
    NAME, check_formula_creation_removed, check_legacy_area_note, paper, seed_legacy_area_note,
)
from verify_reading_marks import open_pdf


def exercise(page, client):
    data = paper('A')
    open_pdf(page, NAME, data)
    page.get_by_label('跳转到页码').fill('2')
    expect(page.get_by_label('跳转到页码')).to_have_value('2')
    check_formula_creation_removed(page)
    seed_legacy_area_note(page, data)
    page.reload()
    open_pdf(page, NAME, data)
    check_legacy_area_note(page)
    page.get_by_role('button', name='放大', exact=True).click()
    check_legacy_area_note(page)
    print(client, 'PASS: formula-area creation removed, saved area opens after reload and zoom', flush=True)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile, sync_playwright() as pw:
        if 'desktop' not in sys.argv:
            with pw.chromium.launch(executable_path=CHROME) as browser:
                page = browser.new_page(viewport={'width': 1400, 'height': 900})
                page.goto(URL)
                exercise(page, 'web')
        if 'web' not in sys.argv:
            with open_reader(pw, Path(profile)) as page:
                exercise(page, 'desktop')
