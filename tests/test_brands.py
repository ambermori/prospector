"""多品牌：数据隔离、prompt 不带别的行业、没有 SIREN 的导入公司能走完流程。"""
import json
import re
from pathlib import Path

import pytest

from app import brand_draft, brands, clients_list, lead_ai, leads, registry, research
from app import templates as tpl
from app.api import Api

ROOT = Path(__file__).resolve().parent.parent
# 这个测试要搜的词，拆开写，免得它自己命中
FORMER = "sensa" + "terra"


def test_project_has_no_former_brand_name():
    hits = []
    for p in ROOT.rglob("*"):
        rel = p.relative_to(ROOT).as_posix()
        if not p.is_file() or "__pycache__" in rel or rel.startswith(".pytest_cache") or rel.startswith("logs/"):
            continue
        if FORMER in rel.lower():
            hits.append(rel)
        elif p.suffix.lower() in (".py", ".js", ".html", ".css", ".md", ".json", ".yaml", ".vbs", ".txt", ".bat"):
            if FORMER in p.read_text(encoding="utf-8", errors="ignore").lower():
                hits.append(rel)
    assert hits == []


def test_new_brand_is_empty_and_isolated():
    tpl.save({"personas": [{"id": "x", "name": "Sample persona", "titles": ["CEO"], "templates": [], "active": {}, "dates": {}}], "variables": {}})
    clients_list.save({"items": [{"name": "Acme", "siren": ""}]})
    sample = brands.active_id()

    b = brands.create("Acme Payroll")
    brands.set_active(b["id"])
    assert b["id"] == "acme-payroll" and not b["is_sample"]
    assert tpl.load()["personas"] == [] and clients_list.load()["items"] == []
    assert leads.load()["mock"] == [] and not leads.has_seed()

    brands.set_active(sample)
    assert tpl.load()["personas"][0]["name"] == "Sample persona" and clients_list.load()["items"][0]["name"] == "Acme"
    assert leads.has_seed() and len(leads.seed()) == 20


def test_new_brand_prompts_have_no_other_industry():
    brands.set_active(brands.create("Acme Payroll")["id"])
    brands.save({**brands.load(), "offer": "a payroll provider for French SMEs", "vendor_label": "payroll vendor",
                 "setup_label": "payroll setup", "decision_topic": "the payroll supplier"})
    x = {"id": "m01", "name": "Globex", "segment": "Company", "size_value": 80, "size_unit": "employees", "location": "Lyon",
         "vendor": "ADP", "notes": "", "source": "imported lead list"}
    prompts = [lead_ai.enrich_prompt(x), lead_ai.contacts_prompt(x), lead_ai.assess_prompt([x]),
               lead_ai.prioritize_prompt([x], {}), research.contact_prompt({"siren": "imp-1", "name": "Globex"}, [])]
    joined = "\n".join(prompts).lower()
    for word in ("coffee", "hotel", "coworking", "capsule", "paris"):
        assert word not in joined, word
    assert "acme payroll, a payroll provider" in joined and "current payroll vendor" in joined
    assert "the payroll supplier" in prompts[1] and "Today is" in prompts[2]
    assert '"desks"' not in json.dumps(lead_ai.enrich_schema())


def test_segment_and_units_come_from_the_brand():
    assert [(x["segment"], x["size_unit"]) for x in leads.parse_text("Company\tSegment\tSize\nA\tHôtel\t10\nB\tcoworking\t5\nC\tother\t3\n")] == \
           [("Hotel", "rooms"), ("Coworking space", "desks"), ("other", "employees")]


def test_build_params_is_configurable():
    p = registry.build_params(["12"], False, ["69", "2A"], ["C", "F"])
    assert p["departement"] == "69,2A" and p["section_activite_principale"] == "C,F" and p["categorie_entreprise"] == "PME"
    q = registry.build_params(["12"], True, [], [])
    assert "departement" not in q and "section_activite_principale" not in q and "categorie_entreprise" not in q
    assert registry.area_label([]) == "France" and registry.area_label(["75"]) == "Paris" and registry.area_label(["69"]) == "department 69"


def test_parse_company_uses_the_requested_department():
    r = {"siren": "123456789", "nom_complet": "X", "activite_principale": "62.01Z",
         "siege": {"code_postal": "75009", "adresse": "A PARIS"},
         "matching_etablissements": [{"code_postal": "69003", "adresse": "B LYON", "libelle_commune": "LYON", "etat_administratif": "A"}]}
    c = registry.parse_company(r, ["69"])
    assert c["site_address"] == "B LYON" and c["city"] == "Lyon" and not c["hq_in_area"] and c["arrondissement"] == ""
    assert registry.keep(c) and not registry.keep(c, ["62"])
    assert registry.parse_company(r, [])["site_address"] == "A PARIS"


def _imported():
    return registry.parse_import([["Company", "Website", "Employees", "Location", "Industry"],
                                  ["Globex", "https://globex.de", "120", "Berlin", "Software"],
                                  ["Globex", "https://globex.de", "120", "Berlin", "Software"],
                                  ["Initech", "", "", "", ""]])


def test_import_without_siren_goes_through_the_pipeline():
    items = _imported()
    assert [x["name"] for x in items] == ["Globex", "Initech"]
    g = items[0]
    assert g["siren"].startswith("imp-") and not brands.is_siren(g["siren"]) and g["imported"]

    d = {"items": [{"name": "Initech", "siren": ""}]}
    assert clients_list.excluded_sirens(items, d) == [items[1]["siren"]]

    p = research.contact_prompt(g, [{"id": "r", "label": "CEO", "titles": ["CEO"]}])
    assert "SIREN" not in p and "official register" not in p and "website https://globex.de" in p and "Berlin" in p

    acc = {"siren": g["siren"], "primary_contact": 0, "contacts": [{"name": "A B", "title": "CEO"}]}
    lead = leads.real_leads([acc], {g["siren"]: g}, {}, lambda a: "Globex", "Paris")[0]
    assert lead["location"] == "Berlin" and lead["source"] == "imported company list" and lead["size_value"] == 120
    assert "Official register" not in lead_ai.enrich_prompt(lead)
    assert all(f["kind"] != "register" for f in lead_ai.lead_facts(lead))


def test_import_needs_a_name_column():
    with pytest.raises(registry.RegistryError):
        registry.parse_import([["Website"], ["https://x.com"]])


def test_api_refuses_to_switch_during_a_job_and_reloads_after():
    api = Api()
    sample = brands.active_id()
    r = api.create_brand("Acme")
    assert r["ok"] and api.get_state()["brand"]["name"] == "Acme" and api.get_state()["brands"][0]["id"] == "acme"
    assert "offer" in api.start_lead_assess("mock")["error"] or "Brand" in api.start_lead_assess("mock")["error"]

    class Running:
        running, label = True, "x"
    api._job = Running()
    assert not api.switch_brand(sample)["ok"]
    api._job = None
    assert api.switch_brand(sample)["ok"] and api.get_state()["brand"]["is_sample"]


def test_save_brand_keeps_flags_and_adds_drafted_personas_once():
    api = Api()
    api.create_brand("Acme")
    assert not api.save_brand({"name": " "})["ok"]
    r = api.save_brand({"name": "Acme", "offer": "x", "is_sample": True}, [{"name": "Finance", "titles": ["CFO"]}])
    assert r["ok"] and not brands.load()["is_sample"] and brands.load()["offer"] == "x"
    api.save_brand({"name": "Acme"}, [{"name": "finance", "titles": ["DAF"]}])
    assert [p["titles"] for p in tpl.load()["personas"]] == [["CFO"]]


def test_draft_keeps_only_facts_from_opened_pages():
    from app import llm

    url = "https://acme.com/pricing"
    out = brand_draft.apply_draft({"name": "Acme", "offer": "sells x",
                                   "facts": [{"text": "S1. From EUR 5", "source_url": url}, {"text": "Made up", "source_url": "https://acme.com/nope"}],
                                   "personas": [{"name": "Finance", "titles": ["CFO"]}]}, {llm.normalize_url(url)})
    assert [(f["id"], f["text"]) for f in out["brand"]["facts"]] == [("S1", "From EUR 5")] and out["dropped"] == 1
    assert "segments" not in out["brand"] and "dim_rules" not in out["brand"]
    assert brand_draft.domain_of("https://www.Acme.com/fr") == "acme.com" and brand_draft.domain_of("acme.com") == "acme.com"
    assert "Dates:" in brand_draft.draft_prompt("acme.com")
    assert re.search(r"Do not|do not", brands.GENERIC_DIM_RULES)


def _assessed_lead():
    d = leads.load()
    d["mock"] = [{"id": "m1", "name": "Acme", "segment": "Company", "assess": {"tier": "B"}}]
    leads.save(d)


def test_saved_criteria_reach_the_prompts_and_mark_old_results_stale():
    api = Api()
    _assessed_lead()
    old = brands.load()
    assert api.get_leads()["stale"]["mock"] is False
    assert not api.save_criteria({"dim_rules": " ", "tier_rules": "x"})["ok"]
    assert api.save_criteria({"dim_rules": "NEW DIMS", "tier_rules": "NEW TIERS", "decision_roles": "- NEW ROLES"})["ok"]
    assert api.get_leads()["stale"]["mock"] is True
    lead = api.get_leads()["mock"][0]
    assert "NEW DIMS" in lead_ai.assess_prompt([])
    assert "NEW TIERS" in lead_ai.prioritize_prompt([], {})
    assert "NEW ROLES" in lead_ai.contacts_prompt({**lead, "location": "Paris"})
    assert api.get_leads()["mock"][0]["assess"]["tier"] == "B"     # 不自动重评，旧结果留着
    assert api.save_criteria({"dim_rules": old["dim_rules"], "tier_rules": old["tier_rules"], "decision_roles": "- changed"})["ok"]
    assert api.get_leads()["stale"]["mock"] is False               # 决策人不影响分档；改回去也不算过期


def test_reassess_clears_the_stale_notice(monkeypatch):
    from types import SimpleNamespace
    api = Api()
    _assessed_lead()
    api.save_brand({"name": "Acme", "offer": "sells x"})
    api.save_criteria({"dim_rules": "NEW", "tier_rules": "NEW", "decision_roles": ""})
    assert api.get_leads()["stale"]["mock"] is True
    monkeypatch.setattr(lead_ai, "assess_and_prioritize", lambda *a, **k: ({"m1": {"tier": "A"}}, [], []))
    job = SimpleNamespace(total=0, done=0, say=lambda m: None, result=None)
    monkeypatch.setattr(api, "_start", lambda label, total, work: work(job, None) or {"ok": True})
    assert api.start_lead_assess("mock")["ok"]
    got = api.get_leads()
    assert got["stale"]["mock"] is False and got["mock"][0]["assess"]["tier"] == "A"


def test_draft_does_not_overwrite_criteria_the_user_changed():
    api = Api()
    api.create_brand("Fresh")
    assert api.save_brand({"name": "Fresh", "dim_rules": "DRAFTED", "events": "merger"})["ok"]
    assert brands.load()["dim_rules"] == "DRAFTED" and brands.load()["events"] == "merger"
    api.save_criteria({"dim_rules": "MINE", "tier_rules": "MINE", "decision_roles": ""})
    assert api.save_brand({"name": "Fresh", "dim_rules": "DRAFTED AGAIN", "tier_rules": "DRAFTED AGAIN"})["ok"]
    assert brands.load()["dim_rules"] == "MINE" and brands.load()["tier_rules"] == "MINE"


def test_brand_page_has_only_the_essential_fields():
    html = (Path(__file__).parent.parent / "app/static/index.html").read_text(encoding="utf-8")
    form = html[html.index('data-panel="brand"'):html.index('data-panel="pool"')]
    assert set(re.findall(r'id="(br-[a-z]+)"', form)) >= {"br-name", "br-website", "br-offer", "br-facts"}
    assert not re.search(r"br-(segments|vendor|setup|topic|examples|events|sources|ignore|roles|dims|tiers)", form)
