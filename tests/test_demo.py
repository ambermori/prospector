import time
from pathlib import Path
from urllib.parse import urlparse

import pytest
from openpyxl import load_workbook

from app import brands, demo, llm, registry
from app.api import Api


def wait(api, result):
    assert result['ok'], result
    for _ in range(500):
        job = api.get_job()
        if job and not job['running']:
            assert not job['error'], job
            return job
        time.sleep(.01)
    pytest.fail('Demo job did not complete')


def offline_only(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('Demo tried to construct an AI client, open a browser or use the network')
    monkeypatch.setattr(llm, 'Client', forbidden)
    monkeypatch.setattr(registry, 'pull', forbidden)
    monkeypatch.setattr('requests.sessions.Session.request', forbidden)
    monkeypatch.setattr('webbrowser.open', forbidden)
    from app import linkedin_check
    monkeypatch.setattr(linkedin_check, 'Browser', forbidden)


def test_first_launch_is_populated_demo_without_personal_data(tmp_path, monkeypatch):
    monkeypatch.setattr(brands, 'ROOT', tmp_path / 'fresh-brands')
    monkeypatch.setattr(brands, 'ACTIVE_PATH', tmp_path / 'fresh-active.json')
    offline_only(monkeypatch)
    api = Api()
    s = api.get_state()
    assert s['demo'] and s['brand']['name'] == 'LumaDesk Demo'
    assert len(api.get_pool()) == 10 and s['campaign']['complete'] == 7
    assert len(s['campaign']['excluded']) == 1
    assert len(api.get_templates()['data']['personas']) == 3
    assert all(not p['missing'] and not p['no_template'] for p in api.get_personalized())
    assert {x['assess']['tier'] for x in api.get_leads()['mock']} == {'A', 'B', 'C'}
    assert {x['status'] for x in api.get_leads()['mock']} == {'ready', 'contacts', 'research'}
    assert len(api.get_leads()['real']) == 7
    assert all(b['is_sample'] for b in s['brands'])
    for text in [p.read_text(encoding='utf-8') for p in brands.ROOT.rglob('*.json')]:
        import re
        for url in re.findall(r'https?://[^\s"<>]+', text):
            assert urlparse(url.rstrip('.,')).hostname.endswith('.invalid'), url


def test_demo_replays_workflow_without_live_dependencies(monkeypatch):
    offline_only(monkeypatch)
    api = Api()
    personal = brands.active_id()
    original = brands.path('brand.json').read_bytes()
    assert api.enter_demo()['ok']
    wait(api, api.start_brand_draft('https://anything.invalid'))
    assert api.get_job()['result']['draft']['brand']['name'] == 'LumaDesk Demo'
    assert api.reset_demo()['ok']
    api.new_campaign()
    wait(api, api.start_pull(['12', '21', '22', '31'], False, [], [], []))
    ids = [c['siren'] for c in api.get_pool()]
    wait(api, api.start_find_linkedin(ids, 'all', 7, 30, 100))
    assert api.get_state()['campaign']['complete'] == 8
    assert api._c['accounts'].get('demo-10') is None  # existing client excluded
    wait(api, api.start_web_enrich(['demo-08']))
    assert api.get_state()['campaign']['complete'] == 9
    for which in ['mock', 'real']:
        wait(api, api.start_lead_enrich(which))
        wait(api, api.start_lead_assess(which))
        assert not api.get_leads()['stale'][which]
    wait(api, api.start_lead_contacts('mock'))
    lead = next(x for x in api.get_leads()['mock'] if x['id'] == 'demo-lead-3')
    assert lead['status'] == 'ready'
    assert not api._start('Accidental live action', 1, lambda *_: pytest.fail('live'))['ok']
    assert not api.open_url('https://example.com') and not api.linkedin_search('Someone', 'A company')
    assert 'Demo Alderworks' in api.get_demo_source('https://company-1.example.invalid/scenario')['text']
    assert api.reset_demo()['ok']
    assert api.get_state()['campaign']['complete'] == 7
    assert len(api.get_state()['campaigns']) == 1
    assert api.leave_demo()['ok'] and brands.active_id() == personal
    assert brands.path('brand.json').read_bytes() == original
    assert not api.get_state()['demo']


def test_demo_exports_and_prompt_records_are_marked():
    api = Api()
    api.enter_demo()
    data = api.get_leads()
    call = data['assess_calls']['mock'][0]
    raw = api.get_call(call['raw'])
    assert raw['ok'] and raw['model'] == 'offline-demo (no AI)' and not raw['tools']
    for result in [api.export_xlsx(), api.export_md(), api.export_part2()]:
        assert result['ok'] and Path(result['path']).exists()
        path = Path(result['path'])
        if path.suffix == '.xlsx':
            wb = load_workbook(path)
            assert demo.NOTICE in wb['DEMO - fictional data']['A1'].value
            assert wb['Personalized outreach'].max_row > 7
        else:
            assert demo.NOTICE in path.read_text(encoding='utf-8')
    priority = next(brands.exports_dir().glob('*prioritisation*.xlsx'))
    assert 'DEMO - fictional data' in load_workbook(priority).sheetnames


def test_enter_demo_is_idempotent_and_does_not_reset_edits():
    api = Api()
    api.enter_demo()
    bid = brands.active_id()
    api.save_brand({'name': 'Edited demo'})
    api.leave_demo()
    api.enter_demo()
    assert brands.active_id() == bid and brands.load()['name'] == 'Edited demo'
    api.reset_demo()
    assert brands.load()['name'] == 'LumaDesk Demo'


def test_demo_uses_filtered_selection_and_refuses_switch_while_running(monkeypatch):
    api = Api()
    api.enter_demo()
    api.new_campaign()
    wait(api, api.start_pull(['22'], False, ['69'], ['J'], []))
    assert [x['name'] for x in api.get_pool()] == ['Demo Willowspark']
    wait(api, api.start_find_linkedin(['demo-09'], 'all', 7, 1, 100))
    assert list(api._c['accounts']) == ['demo-09']
    from types import SimpleNamespace
    api._job = SimpleNamespace(running=True, label='Demo action')
    assert not api.reset_demo()['ok'] and not api.leave_demo()['ok']
