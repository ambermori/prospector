"""Local browser smoke test; no AI calls or changes to brand data."""
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from app.api import Api
# Existing sample data is read only; rendering does not call any mutation API.
api = Api()
snapshot = {"state": api.get_state(), "pool": api.get_pool(),
            "clients": api.get_clients_list(), "templates": api.get_templates(),
            "leads": api.get_leads()}
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    page = browser.new_page(viewport={"width": 1150, "height": 850})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto((root / "app/static/index.html").as_uri())
    page.evaluate("""async () => {
      window.pywebview = {api: {
        get_ui_preferences: async () => ({language:'en'}),
        save_ui_preferences: async language => ({language}),
        get_playbook: async language => GUIDE_FAKE[language] ? `<p>${GUIDE_FAKE[language]}</p>` : (language === 'zh' ? '<p>关键说明</p>' : '<p>Essentials</p>'),
        get_playbook_source: async language => ({text: GUIDE_FAKE[language] || 'Essentials', custom: !!GUIDE_FAKE[language]}),
        save_playbook: async (language, text) => { GUIDE_FAKE[language] = text; return `<p>${text}</p>`; },
        reset_playbook: async language => { delete GUIDE_FAKE[language]; return language === 'zh' ? '<p>关键说明</p>' : '<p>Essentials</p>'; }
      }};
      window.GUIDE_FAKE = {};
      await initPreferences(); bind();
    }""")
    assert page.locator('details.disclosure[open]').count() == 0
    page.locator('[data-panel="pool"] summary').first.click()
    assert page.locator('#pull').is_visible()
    page.locator('#pool-deps').fill('75, 92')
    page.locator('#settings-open').click()
    page.locator('#ui-language').select_option('zh')
    page.wait_for_function("document.documentElement.lang === 'zh-CN'")
    page.locator('#settings-close').click()
    assert page.locator('#pull').inner_text() == '拉取公司池'
    assert page.locator('#pool-deps').input_value() == '75, 92'
    page.evaluate("""() => {
      I18n.text(document.querySelector('#new-campaign'), 'Save');
      document.querySelector('#done-head').innerHTML = '<tr><th><span data-i18n="Company">Company</span></th></tr>';
    }""")
    page.wait_for_function("document.querySelector('#done-head').textContent === '公司'")
    assert page.locator('#new-campaign').inner_text() == '保存'
    page.locator('[data-panel="pool"] summary').first.click()
    page.screenshot(path=str(root / '.ui-zh-preview.png'))
    page.locator('#help').click()
    assert page.locator('#help-body').inner_text() == '关键说明'
    assert page.locator('#help-edit').inner_text() == '编辑'
    assert not page.locator('#help-reset').is_visible()
    page.locator('#help-edit').click()
    assert page.locator('#help-editor').is_visible() and not page.locator('#help-close').is_visible()
    page.locator('#help-editor').fill('我的指南')
    page.keyboard.press('Control+s')
    page.wait_for_function("document.querySelector('#help-body').textContent === '我的指南'")
    assert page.locator('#help-reset').is_visible()
    page.once('dialog', lambda d: d.accept())
    page.locator('#help-reset').click()
    page.wait_for_function("document.querySelector('#help-body').textContent === '关键说明'")
    assert not page.locator('#help-reset').is_visible()
    page.locator('#help-close').click()
    page.locator('#settings-open').click()
    page.locator('#ui-language').select_option('en')
    page.wait_for_function("document.documentElement.lang === 'en'")
    page.keyboard.press('Escape')
    assert not page.locator('#settings-dialog').is_visible()
    assert page.locator('#new-campaign').inner_text() == 'Save'
    assert page.locator('#done-head').inner_text() == 'Company'
    page.evaluate("""async snapshot => {
      Object.assign(window.pywebview.api, {
        get_personalized: async () => [],
      });
      S = snapshot.state; POOL = snapshot.pool; CL = snapshot.clients;
      TP = snapshot.templates; LD = snapshot.leads;
      CUR_P = TP.data.personas[0]?.id || '';
      resetFilters(); renderAll(); renderClients(); renderLeads(); renderBrand();
      I18n.setLanguage('zh');
    }""", snapshot)
    for tab in ['brand', 'pool', 'contacts', 'sequence', 'leads']:
        page.locator(f'[data-tab="{tab}"]').click()
        assert page.locator(f'[data-panel="{tab}"]').is_visible()
        page.screenshot(path=str(root / f'.ui-layout-{tab}.png'))
        page.locator(f'[data-panel="{tab}"] > details.disclosure').evaluate_all('(nodes) => nodes.forEach(n => n.open = true)')
        page.screenshot(path=str(root / f'.ui-layout-{tab}-expanded.png'))
        page.locator(f'[data-panel="{tab}"] > details.disclosure').evaluate_all('(nodes) => nodes.forEach(n => n.open = false)')
    page.locator('[data-tab="pool"]').click()
    assert page.locator('#pool-table').evaluate("el => getComputedStyle(el).tableLayout") == 'fixed'
    if page.locator('#pool-body tr').count():
        assert page.locator('#pool-body tr').first.locator('td').nth(3).evaluate("el => getComputedStyle(el).whiteSpace") == 'nowrap'
    long_name = page.locator('#pool-body .cell-expand').first
    if long_name.count():
        long_name.locator('summary').click()
        assert long_name.evaluate('el => el.open')
        long_name.locator('summary').click()
    for width in [1000, 1400]:
        page.set_viewport_size({'width': width, 'height': 900})
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    page.screenshot(path=str(root / '.ui-zh-preview.png'))
    assert not errors, errors
    browser.close()
print('Browser smoke test passed: disclosures, bilingual controls, drafts, dynamic labels and dialogs.')
