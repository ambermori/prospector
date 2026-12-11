"""Package an actual capture into the reviewable public snapshot; no network calls."""
from pathlib import Path
import hashlib
import json
import sys
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import brands, campaign, registry, settings, templates
from app.config import load_settings

stage = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'temp/live-capture'
out = ROOT / 'app/demo_snapshot'
out.mkdir(parents=True, exist_ok=True)
info = json.loads((stage / 'capture-info.json').read_text(encoding='utf-8'))
def read(name):
    return json.loads((stage / name).read_text(encoding='utf-8'))
def save(name, value):
    path = out / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding='utf-8')

brands.ROOT = stage / 'brands'
brands.ACTIVE_PATH = stage / 'active.json'
brand = read('brand-result.json')
brand.update(id='manutan-public-research', name='Manutan - public research demo', public_snapshot=True, is_demo=True)
save('brand.json', brand)
brands.save({**brand, 'id': brands.active_id()})
data = {'mock': [], 'real': {}, 'assess_calls': {}, 'start_with': {}, 'assess_rules': {}}
assessment = read('assessment-result.json')
original_registry = read('register-result.json')
pool = list(original_registry['pool'])
for company in pool:
    company['executives'] = []  # public company-level dataset; directors are not needed for this demo
accounts, mapping, raw_files = {}, {}, set()
td = templates.empty()
td['variables'] = {'Your Name': 'Your name (example draft)', 'Calendar link': 'https://example.invalid/replace-with-your-own-link'}
for role, name, titles, focus in [
    ('workplace', 'Workplace and facilities', ['Office Manager', 'Workplace Manager', 'Facilities Manager'], 'workplace setup, equipment coordination and day-to-day support'),
    ('operations', 'Operations and people', ['Head of Operations', 'People Operations', 'Procurement'], 'office growth, supplier coordination and purchasing needs'),
    ('leadership', 'Leadership', ['CEO', 'COO', 'Co-founder'], 'who owns workplace equipment purchasing at your company')]:
    persona = templates.new_persona(td, name, titles)
    persona['id'] = 'public-role-' + role
    for touch in templates.TOUCHES:
        body = ('Hi [First Name],\n\nI am looking to understand ' + focus + ' at [Company]. '
                'Would you be the right person to ask about this, or could you point me toward the relevant team?\n\n'
                'This is an illustrative outreach draft for a public-source research example; it has not been sent and does not represent Manutan.\n\n'
                'Best,\n[Your Name]')
        templates.add_template(td, {'touch': touch, 'subject': ('Re: ' if touch == 'followup' else '') + 'Workplace equipment at [Company]',
            'body': body, 'note': 'Hi [First Name], I would like to connect about workplace equipment at [Company]. (Illustrative draft)'},
            'Illustrative template, not a company statement', persona['id'])
save('templates.json', td)

for target in info['targets']:
    name = target.lower()
    captured, contact_capture = read(name + '-result.json'), read(name + '-contacts.json')
    lead = {**captured['lead'], 'enrich': captured['enrich'], 'contacts': contact_capture['contacts']}
    lead['assess'] = assessment['results'][lead['id']]
    lead['calls'] = [captured['call'], contact_capture['call']]
    # Preserve the source result; omit unusably encoded secondary display names instead of guessing a correction.
    people = [p for p in lead['contacts']['people'] if '\ufffd' not in p['name']]
    for person in people:
        person['email'] = ''
    lead['contacts']['people'] = people
    e = lead['enrich']
    website = (e.get('website') or {}).get('value') or ''
    size = (e.get('size') or {}).get('value') or ''
    imported = registry.parse_import([['Company', 'Website', 'Employees', 'Location', 'Industry'],
                                     [target, website, str(size), 'Paris, France', 'Researched public shortlist']])[0]
    imported['source_url'] = (e.get('evidence') or {}).get('source_url', website)
    pool.append(imported)
    sid = imported['siren']
    mapping[lead['id']] = sid
    contacts = []
    for p in people:
        title = p['title'].lower()
        role = 'workplace' if any(w in title for w in ['office', 'workplace', 'facilit']) else 'leadership' if any(w in title for w in ['founder', 'ceo', 'chief operating']) else 'operations'
        contacts.append({'name': p['name'], 'title': p['title'], 'role': 'public-role-' + role,
                         'source_url': p['source_url'], 'check': p['check'], 'confirmed': False,
                         'source_checked_at': info['captured_at'], 'linkedin': {'status': 'not_checked'},
                         'notes': 'Publicly documented business role; current employment and purchasing authority need confirmation.'})
    primary = next((i for i, p in enumerate(contacts) if p['check'] == 'verified'), -1)
    accounts[sid] = {'siren': sid, 'display_name': target, 'website': website, 'website_check': (e.get('website') or {}).get('check', 'missing'),
                     'contacts': contacts, 'primary_contact': primary, 'status': 'complete' if primary >= 0 else 'no_contact',
                     'source': 'web', 'web': True, 'notes': 'Actual web research snapshot; no logged-in LinkedIn check.', 'error': ''}
    data['mock'].append(lead)
    data['real'][sid] = {k: lead[k] for k in ('enrich', 'contacts', 'assess', 'calls')}
    for call in lead['calls']:
        raw_files.add(call['raw'])

save('existing_clients.json', {'updated_at': info['captured_at'], 'items': [
    {'name': pool[i]['name'], 'siren': pool[i]['siren'], 'source': 'Illustrative exclusion only - NOT a claim this is a customer'} for i in (30, 80, 130, 180)]})
save('settings.json', {**settings.defaults(), 'target': len(accounts), 'departments': ['75'], 'sections': ['J', 'K', 'L', 'M', 'N'],
                      'excluded_divisions': ['75', '78', '80', '81']})
c = campaign.new_campaign()
c['id'] = datetime.fromisoformat(info['captured_at']).strftime('%Y%m%d_%H%M%S')
c['pool'], c['accounts'] = pool, accounts
c['created_at'] = info['captured_at']
c['pull'] = {'kept': len(pool), 'total_api': original_registry['total_api'], 'skipped': original_registry['skipped'],
             'params': original_registry['params'], 'pulled_at': info['captured_at'], 'complete_pull': True, 'imported': len(accounts)}
c['reports'] = [{'at': info['captured_at'], 'tried': len(accounts), 'found': sum(x['status'] == 'complete' for x in accounts.values()),
                 'no_contact': sum(x['status'] != 'complete' for x in accounts.values()), 'errors': 0, 'channel': 'web', 'stopped': ''}]
# Actual provider usage, not an invented demo price. This includes the collection and assessment runs.
for path in (stage / 'raw').glob('*.json'):
    from app import llm
    result = llm.parse_response(json.loads(path.read_text(encoding='utf-8'))['response'])
    campaign.add_usage(c, result.model, result.input_tokens, result.output_tokens, result.searches, 0)
    raw_files.add(path.name)
for previous in (out / 'campaigns').glob('*.json'):
    previous.unlink()
save('campaigns/' + c['id'] + '.json', c)
for which in ['mock', 'real']:
    data['assess_calls'][which] = assessment['calls']
    data['start_with'][which] = [{**x, 'id': mapping[x['id']] if which == 'real' else x['id']} for x in assessment['start_with']]
    data['assess_rules'][which] = brands.criteria_hash(brand)
    for call in assessment['calls']:
        raw_files.add(call['raw'])
save('leads.json', data)
key = load_settings()['api_key']
for name in raw_files:
    body = (stage / 'raw' / name).read_bytes()
    assert not key or key.encode() not in body, 'Credential found in public capture'
    raw = json.loads(body)
    assert set(raw) == {'request', 'response'}
    assert 'Authorization' not in raw['request'] and 'api_key' not in raw['request']
    save('raw/' + name, raw)
save('provenance.json', {'captured_at': info['captured_at'], 'registry_endpoint': registry.API,
     'registry_params': original_registry['params'], 'registry_count': len(original_registry['pool']),
     'shortlist': info['targets'], 'models': info['models'], 'actual_model_calls': len(raw_files),
     'notes': ['This is a real capture using app.registry, app.brand_draft and app.lead_ai, not hand-authored research.',
               'Public business roles are source-backed leads, not proof of current employment or purchasing authority.',
               'Four registry companies are demonstration exclusions; no existing customer relationship is claimed.',
               'Tiers and positive/negative signals are original model judgements. Unknown suppliers remain unknown.',
               'Templates are illustrative authored drafts. No messages have been sent.']})
files = {p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in out.rglob('*.json') if p.name != 'manifest.json'}
save('manifest.json', {'snapshot_id': 'public-' + info['captured_at'][:10], 'brand_name': brand['name'],
                      'captured_at': info['captured_at'], 'registry_count': len(original_registry['pool']),
                      'company_count': len(pool), 'shortlist_count': len(accounts), 'files': files})
print(json.dumps({'packaged': str(out), 'registry_companies': len(original_registry['pool']), 'shortlist': len(accounts), 'raw_calls': len(raw_files)}))
