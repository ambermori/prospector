"""2026-10-10：③ 改成 persona + 导入的外联模板（app/templates.py），不再用 AI 写序列。"""
import docx
from openpyxl import load_workbook

from app import campaign, export, research
from app import settings as settings_mod
from sample_data import PRESET_TEXT, ROLES, preset
from app import templates as tpl

S = {**settings_mod.defaults(), "roles": ROLES}


def test_parse_user_templates():
    cands = tpl.parse(PRESET_TEXT)
    assert [c["touch"] for c in cands] == ["email1", "followup"]
    assert all(c["persona_name"] == "Workplace & Office Operations" and c["persona_no"] == "1" for c in cands)
    assert cands[0]["subject"] == "A simpler coffee setup for [Company]"
    assert cands[1]["subject"] == "Re: A simpler coffee setup for [Company]"
    assert cands[0]["body"].startswith("Hi [First Name],\n\nI came across") and cands[0]["body"].endswith("Best,\n[Your Name]")
    assert cands[0]["vars"] == ["Company", "First Name", "Calendar link", "Your Name"]
    assert [tpl.classify(v) for v in cands[0]["vars"]] == ["company", "first_name", "", ""]


def test_parse_blocks_labels_and_linkedin():
    text = """Persona 2: People & HR
Email 1
Subject: Coffee for [Company]'s team
Hi {{first_name}},
body
=====
Subject: Re: Coffee
Hi again
---
LinkedIn message
Hi [First Name], short note.
Persona matters a lot here.
"""
    cands = tpl.parse(text)
    assert [c["touch"] for c in cands] == ["email1", "followup", "connect_body"]  # 旧写法「LinkedIn message」
    assert all(c["persona_name"] == "People & HR" for c in cands)
    assert cands[2]["subject"] == "" and "Persona matters" in cands[2]["body"]  # 正文里的 Persona 不当成标题
    assert cands[0]["vars"] == ["Company", "first_name"]
    # 没有分隔，第二个 Subject 也会切开；没有 Subject 的短段 = 加好友备注
    two = tpl.parse("Subject: A\nHi\nSubject: B\nHello")
    assert [(c["touch"], c["subject"]) for c in two] == [("email1", "A"), ("email1", "B")]
    assert tpl.parse("Hi [First Name], quick note")[0]["touch"] == "connect_note"
    assert tpl.parse("x" * 400)[0]["touch"] == "connect_body"
    # markdown 链接不是占位
    assert tpl.find_vars("see [our site](https://x.fr) and [Company]") == ["Company"]


def test_preset_persona_and_checks():
    d = preset()
    p = d["personas"][0]
    assert [x["name"] for x in d["personas"]] == ["Workplace & Office Operations", "People & Employee Experience",
                                                  "Finance & Procurement"]
    assert "Office & Operations Manager" in p["titles"] and "COO" in p["titles"]
    assert "Office & Operations Manager" not in d["personas"][2]["titles"] and "CFO" in d["personas"][2]["titles"]
    assert len(p["templates"]) == 2 and not d["personas"][1]["templates"]
    w = tpl.check(p, d)
    assert "No InMail template" in w and "No Connection request + after acceptance template" in w
    assert any("Calendar link" in x and "Your Name" in x for x in w)
    d["variables"] = {"calendar LINK": "https://cal.com/x", "Your Name": "Example Sender"}
    assert not any("Variables" in x for x in tpl.check(p, d))
    # 再导入同样的模板 = 重复，不加
    assert tpl.add_template(d, tpl.parse(PRESET_TEXT)[0], "x") is None
    # 导入时 Persona 行对不上已有的 → 新建，没有关键词（② 里标「不搜」）
    t = tpl.add_template(d, {"persona_name": "Hotels", "touch": "email1", "subject": "x", "body": "y"}, "x")
    assert t and d["personas"][-1]["name"] == "Hotels" and d["personas"][-1]["titles"] == []
    assert [r["label"] for r in tpl.search_roles(d)] == [x["name"] for x in d["personas"][:3]]


def test_migrate_old_roles_format():
    roles = [{"id": "office_manager", "label": "Office Manager", "titles": ["Office Manager", "Happiness Manager"]},
             {"id": "workplace", "label": "Workplace / Facility Manager", "titles": ["Workplace Manager"]},
             {"id": "people_hr", "label": "People / HR", "titles": ["HR", "RH"]},
             {"id": "role_db87d7", "label": "新职位", "titles": []}]
    d = {"personas": [{"id": "p1", "name": "Office", "roles": ["office_manager"], "templates": []},
                      {"id": "p2", "name": "People", "roles": ["people_hr"], "templates": []}], "variables": {}}
    assert tpl.migrate(d, roles) and not tpl.migrate(d, roles)
    assert d["personas"][0]["titles"] == ["Office Manager", "Happiness Manager"] and d["personas"][0]["aliases"] == ["office_manager"]
    assert "roles" not in d["personas"][0]
    # 没归到 persona 的职位变成新 persona；空的「新职位」丢掉
    assert [p["name"] for p in d["personas"]] == ["Office", "People", "Workplace / Facility Manager"]
    assert d["personas"][2]["aliases"] == ["workplace"]
    assert tpl.role_ids(d)[:4] == ["p1", "office_manager", "p2", "people_hr"]
    # 旧联系人按 alias 归类，新联系人按 persona id
    assert tpl.persona_for(d, "office_manager")["id"] == "p1" and tpl.persona_for(d, "p2")["id"] == "p2"
    assert tpl.persona_for(d, "operations") is None


def test_render_and_missing():
    vals = {"first_name": "Ana", "company": "Akur8", "title": "Office Manager"}
    out, missing = tpl.render("Hi [First Name] at {{company}}, [Calendar link] / [Your Name]", vals,
                              {"Calendar Link": "https://cal.com/x"})
    assert out == "Hi Ana at Akur8, https://cal.com/x / [Your Name]" and missing == ["Your Name"]


def _acc(siren, name, title, role, evidence, display, status="current"):
    return {"siren": siren, "status": "complete", "display_name": display, "primary_contact": 0,
            "contacts": [{"name": name, "title": title, "role": role, "check": "linkedin",
                          "linkedin": {"status": status, "current_title": title, "current_company": display,
                                       "evidence": evidence}}]}


def test_linkedin_company_and_account_vars():
    a = _acc("1", "Taylor Example", "Office Manager", "office_manager", "Current: Office Manager at AKUR8", "Akur8")
    assert tpl.linkedin_company(a, research.primary(a)) == "Akur8"
    b = _acc("2", "Morgan Example", "Human Resources Office Manager", "people_hr",
             "Current: Human Resources Office Manager at Groupe ADVANCED SCHEMA", "Advanced Schema")
    v = tpl.account_vars(b, research.primary(b))
    assert v["company"] == "Groupe ADVANCED SCHEMA" and v["first_name"] == "Morgan"
    c = _acc("3", "Alex EXAMPLE", "Office Manager", "office_manager", "", "A2 Consulting", status="")
    assert tpl.account_vars(c, research.primary(c))["company"] == "A2 Consulting"
    assert tpl.account_vars(c, research.primary(c))["last_name"] == "Example"
    c["outreach_vars"] = {"company": "A2C", "first_name": ""}
    assert tpl.account_vars(c, research.primary(c))["company"] == "A2C"


def test_personalize_assigns_one_persona_per_company():
    d = preset()
    d["variables"] = {"Calendar link": "https://cal.com/x", "Your Name": "Example Sender"}
    a = _acc("1", "Taylor Example", "Office Manager", "office_manager", "Current: Office Manager at AKUR8", "Akur8")
    h = _acc("2", "Casey Sample", "HR Director", "legal", "Current: HR Director at fifty-five", "fifty-five")
    rows = tpl.personalize([a, h], d, research.primary)
    assert rows[0]["persona"] == "Workplace & Office Operations" and not rows[0]["persona_manual"]
    assert rows[0]["contact"] == "Taylor Example" and rows[0]["status"] == "incomplete"
    assert rows[0]["touches"]["email1"]["subject"] == "A simpler coffee setup for Akur8"
    assert "Hi Taylor," in rows[0]["touches"]["email1"]["body"] and "[" not in rows[0]["touches"]["followup"]["body"]
    assert rows[0]["no_template"] == ["inmail", "connect"] and rows[0]["missing"] == []
    assert rows[1]["status"] == "unassigned" and rows[1]["persona"] == "" and rows[1]["touches"] == {}
    # 手动选 persona 优先于自动归类
    h["outreach_vars"] = {"persona_id": d["personas"][0]["id"], "last_name": "Sample-Example"}
    r = tpl.personalize([h], d, research.primary)[0]
    assert r["persona_manual"] and r["persona"] == "Workplace & Office Operations"
    assert r["contact"] == "Casey Sample-Example" and r["auto"]["full_name"] == "Casey Sample"


def test_contact_found_under_persona_id():
    d = preset()
    fin = d["personas"][2]
    a = _acc("1", "Jean Dupont", "CFO", fin["id"], "Current: CFO at Matera", "Matera")
    assert tpl.personalize([a], d, research.primary)[0]["persona"] == "Finance & Procurement"


def test_export_personalized_sheet(tmp_path):
    c = campaign.new_campaign()
    c["accounts"]["1"] = _acc("1", "Taylor Example", "Office Manager", "office_manager",
                              "Current: Office Manager at AKUR8", "Akur8")
    d = preset()
    d["personas"][0]["dates"] = {"email1": "2026-10-14"}
    p = export.export_xlsx(c, S, out_dir=tmp_path, tdata=d)
    wb = load_workbook(p)
    assert wb.sheetnames == ["Target accounts", "Outreach templates", "Personalized outreach"]
    assert [x.value for x in wb["Outreach templates"][2]][2:5] == ["Email", "Email 1", "2026-10-14"]
    head = [x.value for x in wb["Personalized outreach"][1]]
    row = dict(zip(head, [x.value for x in wb["Personalized outreach"][2]]))
    assert row["Company (as on LinkedIn)"] == "Akur8" and row["Persona"] == "Workplace & Office Operations"
    assert row["Email 1 — date"] == "2026-10-14" and not row["Follow-up — date"]
    assert row["Email 1 — subject"] == "A simpler coffee setup for Akur8"
    assert "no InMail template" in row["Notes"] and "unfilled: Calendar link, Your Name" in row["Notes"]
    assert head[-4:] == ["Connection request — date", "Connection request — note", "After acceptance — message", "Notes"]
    md = export.build_report(c, S, {}, d)
    assert "(no template yet)" in md and "**Email 1** (2026-10-14)" in md and "#### LinkedIn" in md
    assert "| 1 | Akur8 | Taylor Example — Office Manager | Workplace & Office Operations |" in md


def test_read_docx_keeps_blank_lines(tmp_path):
    doc = docx.Document()
    for line in ["Subject: Hello [Company]", "", "Hi [First Name],", "", "Body."]:
        doc.add_paragraph(line)
    p = tmp_path / "t.docx"
    doc.save(p)
    c = tpl.parse(tpl.read_file(p))[0]
    assert c["subject"] == "Hello [Company]" and c["body"] == "Hi [First Name],\n\nBody."


def test_load_without_file_is_empty(tmp_path):
    assert tpl.load(tmp_path / "t.json")["personas"] == []


def test_playbook_renders_html(tmp_path, monkeypatch):
    from app.api import Api
    monkeypatch.setattr(Api, "GUIDE_DIR", tmp_path)  # 本机的自定义指南不影响这条
    html = Api().get_playbook()
    assert "<h1" not in html and "<h2" in html and "persona" in html.lower()


LI_TEXT = """Persona 2: People & Employee Experience

InMail
Subject: Coffee for the [Company] team
Hi [First Name], a quick idea for your office.

Connection request
Hi [First Name], I work with offices in Paris on coffee. Happy to connect.

After acceptance
Thanks for connecting, [First Name]! Would a 15-minute call make sense? [Calendar link]
"""


def test_parse_linkedin_inmail_and_connect():
    cands = tpl.parse(LI_TEXT)
    assert [c["touch"] for c in cands] == ["inmail", "connect_note", "connect_body"]
    assert cands[0]["subject"] == "Coffee for the [Company] team" and cands[1]["subject"] == ""
    merged = tpl.merge_parts(cands)
    assert [c["touch"] for c in merged] == ["inmail", "connect"]
    assert merged[1]["note"].startswith("Hi [First Name], I work") and merged[1]["body"].startswith("Thanks for connecting")
    # 只有一段也成一个 connect；不同 persona 的两段不合并
    solo = tpl.merge_parts([{**cands[2], "persona_name": "Other"}, cands[1]])
    assert [(c["touch"], bool(c["note"]), bool(c["body"])) for c in solo] == [("connect", False, True), ("connect", True, False)]


def test_connect_template_checks_and_personalize():
    d = preset()
    p = d["personas"][1]
    for c in tpl.merge_parts(tpl.parse(LI_TEXT)):
        assert tpl.add_template(d, c, "x", persona_id=p["id"])
    t = tpl.active(p, "connect")
    assert t["note"] and t["body"] and t["subject"] == ""
    assert tpl.is_duplicate(p, tpl.parse(LI_TEXT)[1])  # 预览里的一段对上已有 connect 的备注
    t["note"] = "x" * 250
    assert any("limit is 200 on a free account" in x for x in tpl.check(p, d))
    t["note"] = "Hi [First Name] at [Company]"
    a = _acc("1", "Casey Sample", "HR Director", "people_hr", "Current: HR Director at fifty-five", "fifty-five")
    d["variables"] = {"Calendar link": "https://cal.com/x"}
    r = tpl.personalize([a], d, research.primary)[0]
    assert r["touches"]["connect"]["note"] == "Hi Casey at fifty-five"
    assert r["touches"]["connect"]["body"].endswith("https://cal.com/x")
    assert r["touches"]["inmail"]["subject"] == "Coffee for the fifty-five team"


def test_migrate_old_linkedin_touch():
    d = {"personas": [{"id": "p", "name": "P", "titles": [], "aliases": [], "dates": {"linkedin": "2026-10-20"},
                       "active": {"linkedin": "t1"},
                       "templates": [{"id": "t1", "touch": "linkedin", "subject": "", "body": "Hi"}]}]}
    assert tpl.migrate_touches(d) and not tpl.migrate_touches(d)
    p = d["personas"][0]
    assert p["templates"][0]["touch"] == "connect" and p["templates"][0]["body"] == "Hi" and p["templates"][0]["note"] == ""
    assert p["active"] == {"connect": "t1"} and p["dates"] == {"connect": "2026-10-20"}


def test_remove_var_strips_placeholders():
    d = preset()
    p = d["personas"][0]
    p["templates"][0]["body"] += "\nOr see {{ calendar_link }} ."
    d["variables"] = {"Calendar link": "https://cal.com/x", "Your Name": "Amber"}
    assert tpl.remove_var(d, "calendar LINK") == 2
    for t in p["templates"]:
        assert "Calendar link" not in t["body"] and "calendar_link" not in t["body"]
    assert "here: \n" in p["templates"][0]["body"] or "here:\n" in p["templates"][0]["body"]
    assert "Or see." in p["templates"][0]["body"]
    assert d["variables"] == {"Your Name": "Amber"} and "Calendar link" not in tpl.custom_vars(d)
    assert tpl.remove_var(d, "Company") == 0  # 内置字段不删


def test_company_shown_as_on_linkedin_and_done_columns(tmp_path):
    c = campaign.new_campaign()
    c["accounts"]["2"] = _acc("2", "Morgan Example", "Human Resources Office Manager", "people_hr",
                              "Current: Human Resources Office Manager at FactSet", "Factset France")
    wb = load_workbook(export.export_xlsx(c, S, out_dir=tmp_path, tdata=preset()))
    rows = [[x.value for x in r] for r in wb["Target accounts"].iter_rows()]
    i = next(i for i, r in enumerate(rows) if r[:2] == ["#", "Company"])  # 没凑满 10 家时第一行是缺额说明
    assert rows[i + 1][1] == "FactSet"
    assert settings_mod._fill({})["done_columns"] == ["size", "address", "industry", "source"]
    assert settings_mod._fill({"done_columns": ["siren"]})["done_columns"] == ["siren"]
