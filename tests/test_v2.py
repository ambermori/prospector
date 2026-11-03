"""v2 的本地逻辑：登记库解析、凑满 10 家的调度、联系人核对、导出（都不调 API）。"""
import json
import threading
from pathlib import Path

from app import campaign, export, fill, registry, research
from app import templates as tpl
from app import settings as settings_mod
from sample_data import ROLES, preset

FIX = Path(__file__).parent / "fixtures"
S = {**settings_mod.defaults(), "roles": ROLES}
ROLE_IDS = [r["id"] for r in S["roles"]]


def _page():
    return json.loads((FIX / "registry_page.json").read_text(encoding="utf-8"))


# ---------- registry ----------

def test_parse_company_uses_official_size_and_site_address():
    cs = [registry.parse_company(r) for r in _page()["results"]]
    cafpi = next(c for c in cs if c["siren"] == "000000001")
    assert cafpi["size_label"] == "200–249" and cafpi["size_year"] == "2024"
    assert cafpi["hq_in_area"] and cafpi["site_address"].endswith("75013 PARIS")
    assert cafpi["arrondissement"] == "13"
    assert cafpi["division"] == "66" and cafpi["division_label_en"]
    assert all(e["name"] and "Commissaire" not in e["role"] for e in cafpi["executives"])
    # 总部不在巴黎时，地点取巴黎的营业点
    sn = next(c for c in cs if c["name"] == "EXAMPLE AGENCIES")
    assert not sn["hq_in_area"] and "75016" in sn["site_address"]


def test_keep_drops_field_staff_sectors_and_no_site_address():
    base = {"siren": "1", "division": "62", "site_address": "1 RUE X 75001 PARIS"}
    field_staff = ("75", "78", "80", "81")
    assert registry.keep(base, field_staff)
    for div in ("78", "80", "81", "75"):
        assert not registry.keep(base | {"division": div}, field_staff)
    assert not registry.keep(base | {"site_address": ""})


def test_build_params_defaults_to_pme_and_office_sections():
    p = registry.build_params(["21", "22"], False, ["75"], ["J", "K", "L", "M", "N"])
    assert p["categorie_entreprise"] == "PME" and p["section_activite_principale"] == "J,K,L,M,N"
    assert p["tranche_effectif_salarie"] == "21,22" and p["departement"] == "75"
    assert "categorie_entreprise" not in registry.build_params(["21"], include_groups=True)


def test_default_order_prefers_paris_hq_and_single_office():
    pool = [{"name": "B", "hq_in_area": False, "sites": 1, "size_code": "22"},
            {"name": "A", "hq_in_area": True, "sites": 40, "size_code": "22"},
            {"name": "C", "hq_in_area": True, "sites": 1, "size_code": "21"}]
    assert [c["name"] for c in registry.default_order(pool)] == ["C", "A", "B"]


def test_arrondissement():
    assert registry._arrondissement("75116") == "16"
    assert registry._arrondissement("75008") == "8"
    assert registry._arrondissement("92100") == ""


# ---------- fill ----------

def _fake_find(results):
    def find(siren):
        r = results[siren]
        if r == "error":
            raise RuntimeError("boom")
        return {"siren": siren, "status": r}
    return find


def test_fill_stops_at_target_and_counts():
    order = [str(i) for i in range(30)]
    results = {s: ("complete" if int(s) % 2 == 0 else "no_contact") for s in order}
    accounts = {}

    def on_result(s, acc, err):
        accounts[s] = acc or {"siren": s, "status": "error"}
    rep = fill.run_fill(order, accounts, 10, 40, _fake_find(results), concurrency=3, on_result=on_result)
    assert rep["completed_total"] == 10 and rep["missing"] == 0 and rep["reason"] == "target"
    assert fill.completed_count(accounts) == 10
    assert rep["found"] == 10 and rep["tried"] == rep["found"] + rep["no_contact"]


def test_fill_reports_shortfall_when_pool_runs_out():
    order = [str(i) for i in range(8)]
    results = {s: "complete" for s in order[:6]} | {"6": "no_contact", "7": "error"}
    accounts = {}
    rep = fill.run_fill(order, accounts, 10, 40, _fake_find(results), concurrency=2,
                        on_result=lambda s, a, e: accounts.__setitem__(s, a or {"siren": s, "status": "error"}))
    assert rep["completed_total"] == 6 and rep["missing"] == 4
    assert rep["reason"] == "pool_exhausted" and rep["errors"] == 1 and rep["no_contact"] == 1
    text = fill.summary(rep)
    assert "Only 6 / 10 companies have a contact, 4 short" in text and "loosen the filters" in text


def test_fill_respects_max_tries_and_resumes_without_repeating():
    order = [str(i) for i in range(50)]
    results = {s: ("complete" if int(s) % 5 == 0 else "no_contact") for s in order}
    accounts = {}
    seen = []

    def on_result(s, acc, err):
        seen.append(s)
        accounts[s] = acc
    rep = fill.run_fill(order, accounts, 10, 12, _fake_find(results), concurrency=3, on_result=on_result)
    assert rep["reason"] == "max_tries" and rep["tried"] == 12 and rep["missing"] > 0
    rep2 = fill.run_fill(order, accounts, 10, 100, _fake_find(results), concurrency=3, on_result=on_result)
    assert rep2["completed_total"] == 10
    assert len(seen) == len(set(seen))  # 第二次不会重查


def test_fill_already_complete_and_cancel():
    accounts = {str(i): {"status": "complete"} for i in range(10)}
    rep = fill.run_fill(["x"], accounts, 10, 5, _fake_find({}))
    assert rep["reason"] == "already" and rep["tried"] == 0
    ev = threading.Event()
    ev.set()
    rep = fill.run_fill(["a", "b"], {}, 10, 5, _fake_find({"a": "complete", "b": "complete"}), cancel=ev)
    assert rep["reason"] == "cancelled" and rep["tried"] == 0 and rep["missing"] == 10


def test_removed_accounts_do_not_count_and_are_not_requeried():
    accounts = {"a": {"status": "complete", "removed": True}, "b": {"status": "error"}}
    assert fill.completed_count(accounts) == 0
    assert fill.candidates(["a", "b", "c"], accounts) == ["b", "c"]


# ---------- research ----------

def _company():
    return {"siren": "123", "name": "ACME SAS", "site_address": "1 RUE X 75009 PARIS", "naf": "62.01Z",
            "division_label": "软件 / IT 服务", "size_label": "100–199", "size_year": "2024", "executives": []}


def test_apply_result_requires_named_verified_contact_in_role_list():
    d = {"display_name": "Acme", "website": "https://acme.fr/", "website_source_url": None,
         "contacts": [{"name": None, "title": "Office Manager", "role": "office_manager", "source_url": None},
                      {"name": "Jane Doe", "title": "Head of People", "role": "people_hr",
                       "source_url": "https://www.linkedin.com/in/jane?utm_source=openai"},
                      {"name": "Bob", "title": "CTO", "role": "other", "source_url": "https://acme.fr/team"}],
         "notes": None}
    seen = {research.llm.normalize_url(u) for u in ["https://linkedin.com/in/jane", "https://acme.fr/team"]}
    a = research.apply_result(_company(), d, seen, S["roles"], {})
    assert a["status"] == "complete"
    ct = research.primary(a)
    assert ct["name"] == "Jane Doe" and ct["check"] == "verified" and ct["via_linkedin"]
    assert ct["source_url"] == "https://www.linkedin.com/in/jane"

    # 来源不在搜索结果里 → 不算完成
    a2 = research.apply_result(_company(), d, set(), S["roles"], {})
    assert a2["status"] == "no_contact"
    # 只有 other 职位的具名联系人也不算
    d3 = dict(d, contacts=[d["contacts"][2]])
    assert research.apply_result(_company(), d3, seen, S["roles"], {})["status"] == "no_contact"


def test_contact_prompt_mentions_siren_and_roles():
    p = research.contact_prompt({**_company(), "siren": "123456789"}, S["roles"])
    assert "SIREN 123456789" in p and "office_manager" in p and "never invent" in p


# ---------- export ----------

def test_export_marks_shortfall(tmp_path):
    c = campaign.new_campaign()
    c["pool"] = [registry.parse_company(r) for r in _page()["results"][:3]]
    s1 = c["pool"][0]["siren"]
    c["accounts"][s1] = {"siren": s1, "status": "complete", "display_name": "Cafpi", "website": "https://cafpi.fr",
                         "contacts": [{"name": "Jane Doe", "title": "Office Manager", "role": "office_manager",
                                       "source_url": "https://cafpi.fr/team", "check": "verified", "confirmed": True}],
                         "primary_contact": 0}
    rows = export.account_rows(c)
    assert len(rows) == 1 and rows[0]["Contact person"] == "Jane Doe" and rows[0]["Checked on LinkedIn"] == "yes — confirmed manually"
    md = export.build_report(c, S, {}, preset())
    assert "Only 1 of the required 10 accounts are complete (9 missing)" in md
    assert "### Workplace & Office Operations" in md and "Subject: A simpler coffee setup for [Company]" in md
    p = export.export_xlsx(c, S, out_dir=tmp_path, tdata=preset())
    assert p.exists()


def test_is_client_matches_register_names():
    keys = [research.norm_name(n) for n in ["Greenly", "M6", "Best Western"]]
    assert fill.is_client("GREENLY", keys) and fill.is_client("Greenly SAS", keys)
    assert fill.is_client("M6 PUBLICITE", keys)
    assert not fill.is_client("GREENLYTICS", keys) and not fill.is_client("AKUR8", keys)
