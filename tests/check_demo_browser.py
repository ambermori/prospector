"""Browse actual captured public data without credentials or network access."""
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from app import brands, config, llm, ui_preferences
from app.api import Api


(root / 'temp').mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(prefix='demo-browser-', dir=root / 'temp') as temp:
    temp = Path(temp)
    brands.ROOT = temp / 'brands'
    brands.ACTIVE_PATH = temp / 'active.json'
    config.CONFIG_PATH = temp / 'absent-config.yaml'
    config.SECRETS_PATH = temp / 'absent-secrets.yaml'
    ui_preferences.PATH = temp / 'ui.json'
    Api.GUIDE_DIR = temp / 'guide'
    def no_network(*args, **kwargs):
        raise AssertionError('Demo attempted a live operation')
    llm.Client = no_network
    import requests
    requests.sessions.Session.request = no_network
    api = Api()
    out = root / 'temp' / 'demo-preview'
    out.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page(viewport={'width': 1400, 'height': 1000})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        def invoke(name, args):
            if name == 'open_path':
                return True  # export works; do not launch Excel during automation
            return getattr(api, name)(*args)
        page.expose_function('demo_api', invoke)
        page.goto((root / 'app/static/index.html').as_uri())
        page.evaluate('''() => {
          window.pywebview = {api: new Proxy({}, {get: (_, name) => (...args) => window.demo_api(name, args)})};
          window.dispatchEvent(new Event('pywebviewready'));
        }''')
        page.wait_for_function("typeof S !== 'undefined' && S?.demo && typeof LD !== 'undefined' && LD")
        assert page.locator('[data-panel="brand"]').is_visible()
        assert not page.locator('#nokey').is_visible()
        assert not api.get_state()['has_key']
        page.screenshot(path=str(out / 'brand-en.png'))
        for name in ['pool', 'leads', 'sequence']:
            page.locator(f'[data-tab="{name}"]').click()
            if name == 'sequence':
                page.locator('[data-panel="sequence"] > details').first.locator('summary').click()
            page.screenshot(path=str(out / f'{name}-en.png'))
        page.locator('[data-panel="sequence"] > details').first.evaluate('el => el.open = false')
        page.locator('[data-tab="brand"]').click()
        page.locator('#settings-open').click()
        page.locator('#ui-language').select_option('zh')
        page.wait_for_function("document.documentElement.lang === 'zh-CN'")
        page.locator('#settings-close').click()
        assert page.locator('#demo-next').inner_text() == '前往公司池'
        page.screenshot(path=str(out / 'brand-zh.png'))
        page.locator('#demo-next').click()
        assert page.locator('#pool-body tr').count() == 200
        page.locator('#filter-card summary').click()
        assert page.locator('#f-divisions .chip').count() >= 19
        assert page.locator('#f-arr .chip').count() == 20
        page.screenshot(path=str(out / 'pool-filters-zh.png'))
        page.locator('#f-arr .chip').first.click()
        assert page.locator('#pool-body tr').count() < 200
        page.locator('#f-arr .chip').first.click()
        page.locator('#f-hq').check()
        assert page.locator('#f-hq').is_checked()
        page.locator('#f-hq').uncheck()
        page.locator('#filter-card summary').click()
        page.screenshot(path=str(out / 'pool-zh.png'))
        page.locator('#demo-next').click()
        assert page.locator('#done-body tr').count() == 6
        assert 'Web' in page.locator('#done-body').inner_text()
        assert 'LinkedIn not checked' in page.locator('#done-body').inner_text() or 'LinkedIn' in page.locator('#done-body').inner_text()
        page.screenshot(path=str(out / 'contacts-zh.png'))
        # An attempted actual search without a key is rejected, preserving the snapshot.
        before = api.get_leads()
        page.locator('#ld-assess').evaluate('el => el.click()')
        page.wait_for_function("document.querySelector('#toast').textContent.includes('API')")
        assert api.get_job() is None and api.get_leads() == before
        page.locator('#demo-next').click()
        assert page.locator('#ld-body tr.ld-main').count() == 6
        page.screenshot(path=str(out / 'leads-zh.png'))
        page.locator('#ld-body tr.ld-main').first.click()
        assert page.locator('.ld-detail').count() == 1
        page.screenshot(path=str(out / 'lead-detail-zh.png'))
        page.locator('#ld-assess-call').click()
        page.wait_for_function("!document.querySelector('#help-modal').hidden")
        assert 'gpt-6-luna' in page.locator('#help-body').inner_text()
        page.locator('#help-close').click()
        page.locator('#demo-next').click()
        page.locator('[data-panel="sequence"] > details').first.locator('summary').click()
        assert page.locator('#tp-list .tp-item').count() == 3
        page.locator('.rv-body').first.dblclick()
        editor = page.locator('#tp-main .ed-body:visible').first
        editor.fill('Hi [First Name],\n\nA demo message for [Company].\n[Your Name]')
        page.locator('#tp-main .tp-title').click()
        page.wait_for_timeout(500)
        page.locator('.pz-toggle').first.click()
        assert 'A demo message for' in page.locator('#pz-box').inner_text()
        page.screenshot(path=str(out / 'outreach-zh.png'))
        page.locator('#export-xlsx').click()
        page.wait_for_function("!document.querySelector('#export-msg').hidden")
        assert list(brands.exports_dir().glob('*.xlsx'))
        page.once('dialog', lambda dialog: dialog.accept())
        page.locator('#demo-reset').click()
        page.wait_for_function("document.querySelectorAll('#done-body tr').length === 6")
        page.locator('#demo-leave').click()
        page.wait_for_function("!S.demo")
        page.locator('#demo-banner').wait_for(state='hidden')
        assert not page.locator('#demo-banner').is_visible()
        assert page.locator('#nokey').is_visible()
        page.locator('#demo-open').click()
        page.wait_for_function("S.demo")
        page.locator('#demo-banner').wait_for(state='visible')
        assert page.locator('#demo-banner').is_visible()
        assert not errors, errors
        browser.close()
    print('Real research snapshot browser walkthrough passed; screenshots: ' + str(out))
