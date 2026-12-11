"""Public snapshot integrity, isolation and real refresh behaviour."""
import copy
import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlparse

import pytest
from openpyxl import load_workbook
from app import brands, leads, llm, registry
from app import public_demo as demo
from app.api import Api


def wait(api, result):
    assert result['ok'], result
    for _ in range(500):
        job = api.get_job()
        if job and not job['running']:
            assert not job['error'], job
            return job
        time.sleep(.01)
    pytest.fail('Job did not complete')


def forbid_network(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('Browsing saved data unexpectedly made a live request')
    monkeypatch.setattr(llm, 'Client', forbidden)
    monkeypatch.setattr('requests.sessions.Session.request', forbidden)
    monkeypatch.setattr('webbrowser.open', forbidden)


def test_bundle_has_actual_sources_model_responses_and_complete_filter_dimensions():
    meta = demo.manifest()
    for name, digest in meta['files'].items():
        assert hashlib.sha256((demo.BUNDLE / name).read_bytes()).hexdigest() == digest
    pool = json.loads(next((demo.BUNDLE / 'campaigns').glob('*.json')).read_text(encoding='utf-8'))['pool']
    official = [c for c in pool if not c.get('imported')]
    assert len(official) == 1259
    assert len({c['division'] for c in official}) == 19
    assert {int(c['arrondissement']) for c in official if c['arrondissement']} == set(range(1, 21))
    assert {c['size_code'] for c in official} == {'21', '22', '31'}
    calls = [json.loads(p.read_text(encoding='utf-8')) for p in (demo.BUNDLE / 'raw').glob('*.json')]
    assert len(calls) == 15
    assert all('demo_record' not in c and c['request'].get('model') for c in calls)
    assert any(c['request'].get('tools') for c in calls)
    assert any(not c['request'].get('tools') for c in calls)
    assert all(llm.parse_response(c['response']).text for c in calls)
    assert not any('Authorization' in c['request'] or 'api_key' in c['request'] for c in calls)


def test_first_launch_and_browsing_need_no_key_or_network(tmp_path, monkeypatch):
    monkeypatch.setattr(brands, 'ROOT', tmp_path / 'fresh-brands')
    monkeypatch.setattr(brands, 'ACTIVE_PATH', tmp_path / 'active.json')
    forbid_network(monkeypatch)
    api = Api()
    assert api.get_state()['demo'] and brands.load()['public_snapshot']
    assert len(api.get_pool()) == 1265 and api.get_state()['campaign']['complete'] == 6
    assert len(api.get_state()['campaign']['excluded']) == 4
    assert len(api.get_leads()['mock']) == len(api.get_leads()['real']) == 6
    assert len(api.get_templates()['data']['personas']) == 3
    assert all(not row['no_template'] and not row['missing'] for row in api.get_personalized())
    assert all(a['source'] == 'web' for a in api._c['accounts'].values())
    assert all(ct.get('linkedin', {}).get('status') != 'current' for a in api._c['accounts'].values() for ct in a['contacts'])
    assert all(x['calls'] and x['assess']['facts'] for x in api.get_leads()['mock'])
    calls = [c for x in api.get_leads()['mock'] for c in x['calls']] + api.get_leads()['assess_calls']['mock']
    assert api.get_leads()['usd'] == round(sum(c['usd'] for c in calls), 2)


def test_missing_key_does_not_fake_a_refresh(monkeypatch):
    import app.api as module
    api = Api(); api.enter_demo()
    conf = module.load_settings(); conf['api_key'] = ''
    monkeypatch.setattr(module, 'load_settings', lambda: conf)
    forbid_network(monkeypatch)
    before = brands.path('leads.json').read_bytes()
    for request in [lambda: api.start_lead_enrich('mock', ['public-qonto']), lambda: api.start_lead_assess('mock'), lambda: api.start_lead_contacts('mock', ['public-qonto']), lambda: api.start_brand_draft('https://example.com')]:
        result = request()
        assert not result['ok'] and 'API key' in result['error']
    assert brands.path('leads.json').read_bytes() == before
    assert api.get_job() is None


def test_registry_refresh_uses_registry_even_without_ai_key(monkeypatch):
    import app.api as module
    api = Api(); api.enter_demo()
    conf = module.load_settings(); conf['api_key'] = ''
    monkeypatch.setattr(module, 'load_settings', lambda: conf)
    called = []
    def pull(*args, **kwargs):
        called.append(args)
        return {'pool': [], 'total_api': 0, 'skipped': 0, 'params': {}}
    monkeypatch.setattr(registry, 'pull', pull)
    monkeypatch.setattr(llm, 'Client', lambda *a, **k: pytest.fail('Registry needs no AI client'))
    wait(api, api.start_pull(['21'], False, ['75'], [], []))
    assert called and api.get_pool() == []


def test_reassessment_calls_real_pipeline_and_preserves_source_facts(monkeypatch):
    import app.api as module
    from app import lead_ai
    api = Api(); api.enter_demo()
    conf = module.load_settings(); conf['api_key'] = 'test-only-key'
    monkeypatch.setattr(module, 'load_settings', lambda: conf)
    class Client:
        meter = llm.Meter()
    monkeypatch.setattr(llm, 'Client', lambda *_: Client())
    seen = []
    def run(client, rows, prices, which, **kwargs):
        seen.extend(rows)
        return {x['id']: {**x['assess'], 'next_action': 'New pipeline output'} for x in rows}, [], []
    monkeypatch.setattr(lead_ai, 'assess_and_prioritize', run)
    wait(api, api.start_lead_assess('mock'))
    assert len(seen) == 6 and all(x.get('enrich') for x in seen)
    assert all(x['assess']['next_action'] == 'New pipeline output' for x in api.get_leads()['mock'])


def test_snapshot_exports_are_usable_and_records_are_actual():
    api = Api(); api.enter_demo()
    call = api.get_leads()['assess_calls']['mock'][0]
    record = api.get_call(call['raw'])
    assert record['ok'] and record['model'] != 'offline-demo (no AI)'
    for result in [api.export_xlsx(), api.export_md(), api.export_part2()]:
        path = Path(result['path']); assert result['ok'] and path.exists()
        if path.suffix == '.xlsx':
            wb = load_workbook(path)
            assert demo.NOTICE in wb['Public research snapshot']['A1'].value
            assert wb['Personalized outreach'].max_row > 6
        else:
            assert demo.NOTICE in path.read_text(encoding='utf-8')
    assert 'Public research snapshot' in load_workbook(next(brands.exports_dir().glob('*prioritisation*.xlsx'))).sheetnames


def test_reset_and_mode_switch_do_not_change_personal_brand():
    api = Api(); personal = brands.active_id(); original = brands.path('brand.json').read_bytes()
    api.enter_demo(); bid = brands.active_id()
    api.save_brand({'name': 'Edited public example'})
    api.leave_demo(); assert brands.active_id() == personal
    api.enter_demo(); assert brands.active_id() == bid and brands.load()['name'] == 'Edited public example'
    api.reset_demo(); assert brands.load()['name'] == demo.manifest()['brand_name']
    api.leave_demo(); assert brands.path('brand.json').read_bytes() == original
