"""Explicitly collect public company data using configured paid AI services. Cached captures are reused."""
from pathlib import Path
import sys,json,shutil,concurrent.futures,datetime
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from app import brands,brand_draft,lead_ai,llm,registry
from app.config import load_settings
stage=root/'temp/live-capture'
stage.mkdir(parents=True,exist_ok=True)
brands.ROOT=stage/'brands'; brands.ACTIVE_PATH=stage/'active.json'
conf=load_settings(); conf['timeout']=120
meter=llm.Meter()
def write(name,data):
 (stage/name).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
def client(): return llm.Client(conf,raw_dir=stage/'raw',meter=meter)
if not brands._ids():
 b=brands.create('Public research example'); brands.set_active(b['id'])
b=brands.load()
if not (stage/'brand-result.json').exists():
 print('Researching public Manutan brand information...',flush=True)
 drafted=brand_draft.draft(client(),'https://www.manutan-group.com/en/our-brands/our-distributor-brands/manutan')
 b={**b,**drafted['brand'],'name':'Manutan - public research example','website':'https://www.manutan-group.com/en/our-brands/our-distributor-brands/manutan','is_demo':True,'public_snapshot':True,'is_sample':True}
 b['decision_topic']='office furniture and workplace equipment procurement'
 b['vendor_label']='office equipment supplier'; b['setup_label']='workplace equipment setup'
 b['setup_examples']='office furniture vendor, equipment leasing partner or facilities provider'
 b['decision_roles']='For companies: Workplace/Office/Facilities Manager first; Operations or Procurement leader next; a founder or CEO only when no relevant operating buyer can be sourced. Publicly documented current role only.'
 b['events']='office move, new headquarters, workspace expansion, equipment refresh or growth with an explicitly published date'
 b['dim_rules']=brands.GENERIC_DIM_RULES+'\nOffice-equipment example: office-based organisations with substantial shared workspaces have stronger commercial potential. A recent completed headquarters move can mean the supplier has already been chosen; do not treat it as proof of open procurement. Unknown vendor or contract status is an information gap, not a switching advantage. Public company size can be global, not the Paris office count.'
 b['tier_rules']=brands.GENERIC_TIER_RULES
 b['report_notes']=['Public-source research example, not affiliated with or endorsed by Manutan or any target company.','Company facts were actually searched by Prospector. Tiers are model judgements, not evidence of buying intent. Unknown suppliers and unverified contact roles remain gaps.','No existing customer relationship is claimed for any company in this example. Outreach templates are illustrative drafts and have never been sent.']
 write('brand-result.json',b)
else: b=json.loads((stage/'brand-result.json').read_text(encoding='utf-8'))
brands.save(b)

def capture_registry():
 if (stage/'register-result.json').exists(): return
 print('Fetching real French registry company pool...',flush=True)
 result=registry.pull(['21','22','31'],False,['75'],['J','K','L','M','N'],['75','78','80','81'],progress=lambda page,pages,n:print(f'Registry {page}/{pages}; {n} kept',flush=True))
 write('register-result.json',result)
 print(f"Registry finished: {len(result['pool'])} companies",flush=True)

def research_target(pair):
 name,domain=pair
 slug=name.lower(); path=stage/f'{slug}-result.json'
 if path.exists():
  data=json.loads(path.read_text(encoding='utf-8'))
 else:
  lead={'id':'public-'+slug,'name':name,'segment':'Company','location':'Paris, France','size_value':None,'size_unit':'employees','vendor':'Unknown','notes':f'Identify the company using its official website {domain}. Prefer primary sources; do not infer a vendor or buying intent.'}
  print('Searching company: '+name,flush=True)
  e,call=lead_ai.enrich_account(client(),lead,conf['prices'])
  data={'lead':lead,'enrich':e,'call':call}; write(path.name,data)
 row={**data['lead'],'enrich':data['enrich']}
 cp=stage/f'{slug}-contacts.json'
 if not cp.exists():
  print('Searching public decision-maker roles: '+name,flush=True)
  people,call=lead_ai.find_contacts(client(),row,conf['prices'])
  # Avoid republishing personal contact details; public name, business role and source suffice.
  for person in people['people']: person['email']=''
  people['generic']={}
  write(cp.name,{'contacts':people,'call':call})
 print('Completed '+name+': '+data['enrich']['match'],flush=True)
 return row

targets=[('Qonto','qonto.com'),('Alan','alan.com'),('Pennylane','pennylane.com'),('Pigment','pigment.com'),('Swile','swile.co'),('Malt','malt.com')]
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
 registry_future=executor.submit(capture_registry)
 futures=[executor.submit(research_target,pair) for pair in targets]
 rows=[future.result() for future in futures]
 registry_future.result()
for row in rows:
 extra=json.loads((stage/(row['name'].lower()+'-contacts.json')).read_text(encoding='utf-8'))
 row['contacts']=extra['contacts']
if not (stage/'assessment-result.json').exists():
 print('Running actual assessment and prioritisation on collected facts...',flush=True)
 results,start,calls=lead_ai.assess_and_prioritize(client(),rows,conf['prices'],'public_demo',say=lambda m:print(m,flush=True))
 write('assessment-result.json',{'results':results,'start_with':start,'calls':calls})
write('capture-info.json',{'captured_at':datetime.datetime.now().astimezone().isoformat(),'targets':[x[0] for x in targets],'models':{'search':conf['search_model'],'assessment':conf['writing_model']},'usage_this_run':meter.snapshot(conf['prices'])})
print('REAL CAPTURE COMPLETE',json.dumps(meter.snapshot(conf['prices'])),flush=True)
