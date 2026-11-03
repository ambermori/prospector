import datetime
import json

from app import export_part2, lead_ai, leads, llm


def _seen(*urls):
    return {llm.normalize_url(u) for u in urls}


def _lead(name="Example Company 08"):
    return next(x for x in leads.seed() if x["name"] == name)


def _real():
    acc = {"siren": "345370019", "primary_contact": 0,
           "contacts": [{"name": "Jane Doe", "title": "Office Manager",
                         "linkedin": {"status": "current", "url": "https://www.linkedin.com/in/jd"}}]}
    pool = {"345370019": {"name": "FACTSET FRANCE", "size_label": "200–249", "size_year": "2023", "arrondissement": "9",
                          "division_label_en": "Information services", "naf": "63.11Z"}}
    return leads.real_leads([acc], pool, {}, lambda a: "FactSet")[0]


def test_seed_matches_case_list():
    rows = leads.seed()
    assert len(rows) == 20 and len({x["id"] for x in rows}) == 20
    assert {x["segment"] for x in rows} == {"Company", "Coworking space", "Hotel"}
    h = _lead("Example Hotel 13")
    assert (h["size_value"], h["size_unit"], h["vendor"]) == (70, "rooms", "Competitor: Segafredo")


def test_old_scoring_fields_are_dropped_on_load(tmp_path):
    p = tmp_path / "leads.json"
    old = {"settings": {"weights": {}}, "score_calls": {"mock": {}}, "mock": [dict(_lead(), ai={"vendor": {"score": 4}})],
           "real": {"1": {"ai": {}, "enrich": {"match": "exact"}}}}
    p.write_text(json.dumps(old), encoding="utf-8")
    d = leads.load(p)
    assert "settings" not in d and "score_calls" not in d and "ai" not in d["mock"][0]
    assert d["real"]["1"] == {"enrich": {"match": "exact"}}


def test_status_rules():
    x = _lead()
    assert leads.status(x) == "research"                       # 没补充 / 身份没核实
    x["enrich"] = {"match": "none", "rejected": []}
    assert leads.status(x) == "research"
    x["enrich"] = {"match": "exact"}
    assert leads.status(x) == "contacts"
    x["contacts"] = {"people": [{"name": "Ana", "title": "GM", "decision_maker": True, "check": "unverified"}]}
    assert leads.status(x) == "contacts"                       # 来源对不上的不算
    x["contacts"]["people"][0]["check"] = "verified"
    assert leads.status(x) == "ready"
    r = dict(_real(), enrich={"match": "exact"})
    assert leads.status(r) == "ready" and leads.contact_of(r)["via"] == "linkedin"


def test_ranked_by_tier_then_start_with():
    rows = leads.seed()[:4]
    rows[0]["assess"] = {"tier": "B"}
    rows[1]["assess"] = {"tier": "A"}
    rows[2]["assess"] = {"tier": "A"}
    out = leads.ranked(rows, [{"id": rows[2]["id"], "reason": "x"}])
    assert [x["id"] for x in out] == [rows[2]["id"], rows[1]["id"], rows[0]["id"], rows[3]["id"]]
    assert out[0]["start"] and not out[1]["start"] and out[0]["status"] == "research"


def test_lead_facts_kinds_and_ids():
    m = _lead("Example Hotel 01")
    f = lead_ai.lead_facts(m)
    assert [x["id"] for x in f] == ["F1", "F2", "F3", "F4"] and {x["kind"] for x in f} == {"list"}
    assert "45 rooms" in f[0]["fact"]
    r = _real()
    r["enrich"] = lead_ai.apply_enrich({
        "match": "exact", "positioning": "Financial data", "positioning_source_url": "https://f.com/a",
        "events": [{"what": "Moved", "date": "2026", "source_url": "https://other.com/x"}]}, _seen("https://f.com/a"))
    f = lead_ai.lead_facts(r)
    kinds = [x["kind"] for x in f]
    assert kinds.count("register") == 3 and kinds.count("web") == 1      # 来源对不上的动态不算
    assert "200–249 employees" in f[0]["fact"] and not any("vendor" in x["fact"].lower() for x in f)


def test_enrich_drops_namesake_and_unverified():
    d = {"match": "none", "match_evidence": "no hotel of that name", "match_source_url": None,
         "rejected_candidates": [{"name": "Hotel Paris Opera", "location": "Paris 9e", "url": "https://x.com/hpo",
                                  "reason": "different name"}],
         "website": "https://x.com/hpo", "size_value": 71, "size_unit": "rooms", "size_source_url": "https://x.com/hpo"}
    e = lead_ai.apply_enrich(d, _seen("https://x.com/hpo"))
    assert e["match"] == "none" and "size" not in e and e["rejected"][0]["check"] == "verified"
    assert lead_ai.lead_facts(dict(_lead("Example Hotel 13"), enrich=e))[-1]["kind"] == "list"


def test_contacts_keep_email_only_when_verified():
    d = {"people": [{"name": "Ana", "title": "GM", "decision_maker": True, "linkedin_url": None,
                     "email": "ana@h.fr", "source_url": "https://h.fr/team"},
                    {"name": "Bob", "title": "F&B", "decision_maker": False, "linkedin_url": None,
                     "email": "bob@h.fr", "source_url": "https://other.fr"}],
         "generic_email": "contact@h.fr", "generic_phone": None, "generic_source_url": "https://h.fr/contact", "notes": None}
    c = lead_ai.apply_contacts(d, _seen("https://h.fr/team", "https://h.fr/contact"))
    assert c["people"][0]["email"] == "ana@h.fr" and c["people"][1]["email"] == ""


def test_parse_pasted_table():
    text = "Company Name\tSegment\tSize\tLocation\tCurrent Vendor\tNotes\n" \
           "Hotel X\tHotel\t45 rooms\tParis 9e\tUnknown\tBoutique\nAcme\tCompany\t1 200 employees\tParis\t\t\n"
    rows = leads.parse_text(text)
    assert [(x["name"], x["size_unit"], x["size_value"], x["vendor"]) for x in rows] == \
           [("Hotel X", "rooms", 45, "Unknown"), ("Acme", "employees", 1200, "Unknown")]


def test_prompts_are_qualitative_and_cite_sources():
    p = lead_ai.assess_prompt(leads.seed()[:2])
    assert "do not give numerical scores" in p and "Unknown vendor is a GAP, not" in p and "No known event = Unknown" in p
    assert "sample brand website" in p and '"kind": "list"' in p and "Example Hotel 01" in p
    real = dict(_real(), enrich={"match": "exact"})
    assert "identity verified online" in lead_ai.assess_prompt([real])
    q = lead_ai.prioritize_prompt(leads.seed()[:1], {"m01": {k: {} for k in (*leads.DIMENSIONS, "confidence", "confidence_reason")}})
    assert "Never put a lead in C only because" in q and "not predicted conversion" in q
    s = json.dumps(lead_ai.assess_schema())
    assert "score" not in s and "Strong" in s


def test_real_lead_prompt_has_siren():
    x = _real()
    assert x["size_value"] == 200 and x["location"] == "Paris 9e"
    p = lead_ai.enrich_prompt(x)
    assert "FACTSET FRANCE, SIREN 345370019" in p and "SIREN matches" in p
    assert "SIREN" not in lead_ai.enrich_prompt(_lead())


class _FakeClient:
    """按顺序返回两次调用的 JSON（评估、分档），记下 prompt。"""

    def __init__(self, outs, raw_dir):
        self.s = {"timeout": 240}
        self.outs, self.prompts, self.raw_dir = list(outs), [], raw_dir

    def write_json(self, *, prompt, schema, name, tag, instructions=""):
        self.prompts.append(prompt)
        out = self.outs.pop(0)
        f = self.raw_dir / f"{tag}.json"
        f.write_text(json.dumps({"request": {"model": "gpt-6-luna", "input": prompt},
                                 "response": {"model": "gpt-6-luna", "output": [{"type": "message", "content": [
                                     {"type": "output_text", "text": json.dumps(out)}]}]}}), encoding="utf-8")
        return llm.Result(data=out, text=json.dumps(out), model="gpt-6-luna", raw_path=str(f))


def _dim(a, pos=(), neg=(), gaps=()):
    return {"assessment": a, "positives": list(pos), "negatives": list(neg), "gaps": list(gaps)}


def test_assess_and_prioritize_and_report(tmp_path, monkeypatch):
    monkeypatch.setattr("app.brands.raw_dir", lambda: tmp_path)
    rows = [_lead("Example Hotel 13"), _lead("Example Company 05")]
    a1 = {"leads": [
        {"id": rows[0]["id"], "potential": _dim("Moderate", [{"signal": "70 rooms", "fact_ids": ["F1"], "kind": "fact"}]),
         "switching": _dim("Weak", neg=[{"signal": "Segafredo contract", "fact_ids": ["F3", "F99"], "kind": "fact"}]),
         "timing": _dim("Unknown", gaps=["no dated event"]), "fit": _dim("Strong"),
         "confidence": "Medium", "confidence_reason": "list data only"},
        {"id": rows[1]["id"], "potential": _dim("Weak"), "switching": _dim("Unknown"), "timing": _dim("Unknown"),
         "fit": _dim("Moderate"), "confidence": "Low", "confidence_reason": "list only"}]}
    a2 = {"leads": [{"id": rows[0]["id"], "tier": "B", "rationale": "barrier", "strongest_positive": "size",
                     "main_risk_or_gap": "Segafredo", "next_action": "nurture", "borderline_note": ""},
                    {"id": rows[1]["id"], "tier": "C", "rationale": "18 staff", "strongest_positive": "-",
                     "main_risk_or_gap": "too small", "next_action": "skip", "borderline_note": ""}],
          "start_with": [{"id": rows[0]["id"], "reason": "biggest"}, {"id": "nope", "reason": "x"}]}
    c = _FakeClient([a1, a2], tmp_path)
    res, start, calls = lead_ai.assess_and_prioritize(c, rows, {}, "mock", say=lambda m: None)
    assert c.s["timeout"] == 600 and len(calls) == 2 and [x["kind"] for x in calls] == ["assess", "prioritize"]
    h = res[rows[0]["id"]]
    assert h["tier"] == "B" and h["switching"]["negatives"][0]["fact_ids"] == ["F3"] and h["switching"]["bad_refs"] == ["F99"]
    assert h["facts"][0]["id"] == "F1" and [s["id"] for s in start] == [rows[0]["id"]]
    assert '"assessment": "Weak"' in c.prompts[1]      # 分档那次拿到的是评估结果

    for x in rows:
        x["assess"] = res[x["id"]]
        x["enrich"] = {"match": "none", "rejected": [{"name": "Hôtel Peyris Opéra", "location": "Paris 9e", "url": "https://p.fr",
                                                      "reason": "different name", "check": "verified"}]}
    data = {"mock": leads.ranked(rows, start), "real": [], "assess_calls": {"mock": calls}, "start_with": {"mock": start},
            "rules": {"dims": "d", "tiers": "t", "facts": []}, "brand": {"name": "Sample", "setup_label": "setup", "report_notes": []}}
    md = export_part2.build_report(data)
    assert "Start with:" in md and "Example Hotel 13" in md and "Unknown is not negative" in md
    assert "Step 2 - assess all leads" in md and "Step 3 - prioritise" in md and "Assessments:" in md
    assert "Score" not in md and "Needs account research" in md
    p = export_part2.export(data, out_dir=tmp_path)
    assert p.exists() and p.with_suffix(".xlsx").exists()


AS_OF = datetime.date(2026, 10, 13)


def test_date_check_windows():
    w = lambda s: (lead_ai.date_check(s, AS_OF) or {}).get("window")  # noqa: E731
    assert w("New space, opened early 2026") == "within"
    assert lead_ai.date_check("opened early 2026", AS_OF)["months_ago"] == [6, 9]
    assert w("Boutique hotel, renovated 2025") == "partly"          # 不能把 "nov" 当成十一月
    assert w("Moved in 2024") == "outside"
    assert w("SaaS company, recently moved offices") == "undated"
    assert w("Opening in Q1 2027") == "future"
    assert w("2026-09-08") == "within"
    assert w("Insurance brokerage, HQ office") is None


def test_lead_facts_carry_date_check_and_prompt_has_today():
    seed = {x["name"]: x for x in leads.seed()}
    f = lead_ai.lead_facts(seed["Example Coworking space 15"], AS_OF)[-1]
    assert "already in the past" in f["fact"] and f["date"]["window"] == "within"
    p = lead_ai.assess_prompt(leads.seed(), AS_OF)
    assert "Today is 2026-10-13" in p and "not an upcoming window" in p and '"date"' not in p
    assert "Today is 2026-10-13" in lead_ai.prioritize_prompt(leads.seed()[:1], {}, AS_OF)


def test_timing_flags():
    seed = {x["name"]: x for x in leads.seed()}
    facts = lead_ai.lead_facts(seed["Example Coworking space 15"], AS_OF)
    ok = {"timing": {"assessment": "Strong", "positives": [
        {"signal": "Opened about 6-9 months ago", "fact_ids": ["F4"]}]}}
    assert lead_ai.timing_flags(ok, facts) == []
    bad = {"timing": {"assessment": "Strong", "positives": [
        {"signal": "Scheduled to open, so shape coffee before launch", "fact_ids": ["F4"]}]}}
    assert len(lead_ai.timing_flags(bad, facts)) == 1
    hotel = lead_ai.lead_facts(seed["Example Hotel 01"], AS_OF)
    strong_2025 = {"timing": {"assessment": "Strong", "positives": [{"signal": "Renovated", "fact_ids": ["F4"]}]}}
    assert "no cited fact is dated within" in lead_ai.timing_flags(strong_2025, hotel)[0]
