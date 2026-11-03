"""2026-10-10：已有客户名单导入、LinkedIn 直接找首要联系人、顺序执行 / 分批 / 被拦停止、网页补充后的 LinkedIn 确认。"""
from openpyxl import Workbook

from app import clients_list as cl, fill, linkedin_check as lc, research
from sample_data import ROLES
from app.llm import Result

ANA = "https://www.linkedin.com/in/prospector-test-contact-b/"
EDOUARD = "https://www.linkedin.com/in/edouard-d/"
CAMILLE = "https://www.linkedin.com/in/camille-a-b25a29b7/"


# ---------- 已有客户名单 ----------

def test_parse_text_and_csv_variants():
    assert cl.parse_text("Greenly\nM6\n\n") == [{"name": "Greenly", "siren": ""}, {"name": "M6", "siren": ""}]
    rows = cl.parse_text("Company;SIREN\nfifty-five;518 864 848\nAkur8;")
    assert rows == [{"name": "fifty-five", "siren": "518864848"}, {"name": "Akur8", "siren": ""}]
    # 没表头、名称格子里自带 SIREN
    assert cl.parse_text("Matera 811 111 111") == [{"name": "Matera", "siren": "811111111"}]


def test_parse_xlsx_with_header(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Client", "Ville", "SIRET"])
    ws.append(["Pigment", "Paris", "85274512300011"])
    ws.append(["Algofi", "Paris", None])
    p = tmp_path / "clients.xlsx"
    wb.save(p)
    assert cl.parse_file(p) == [{"name": "Pigment", "siren": "852745123"}, {"name": "Algofi", "siren": ""}]


def test_merge_append_dedupes_and_replace(tmp_path):
    path = tmp_path / "c.json"
    d = cl.load(path)
    assert len(d["items"]) == 0  # 新品牌：名单是空的
    d2 = cl.merge(d, [{"name": "GREENLY SAS", "siren": ""}, {"name": "Akur8", "siren": "819013212"}], "append", "导入：x")
    assert len(d2["items"]) == 2
    d3 = cl.merge(d2, [{"name": "Akur8", "siren": "819013212"}], "replace", "导入：y")
    assert [i["name"] for i in d3["items"]] == ["Akur8"]


def test_is_excluded_by_siren_or_name():
    d = {"items": [{"name": "Greenly", "siren": ""}, {"name": "fifty-five", "siren": "518864848"}]}
    ks = cl.keys(d)
    assert cl.is_excluded({"siren": "1", "name": "GREENLY"}, ks)
    assert cl.is_excluded({"siren": "518864848", "name": "55 SAS"}, ks)  # 登记名和品牌名不同，靠 SIREN
    assert not cl.is_excluded({"siren": "2", "name": "GREENLYTICS"}, ks)
    pool = [{"siren": "518864848", "name": "55 SAS"}, {"siren": "3", "name": "AKUR8"}]
    assert cl.excluded_sirens(pool, d) == ["518864848"]


# ---------- LinkedIn 直接找 ----------

class FakeBrowser:
    def __init__(self, pages_by_kw):
        self.pages_by_kw = pages_by_kw
        self.pages = 0
        self.urls = []

    def read(self, url):
        self.pages += 1
        self.urls.append(url)
        for kw, page in self.pages_by_kw.items():
            if kw in url:
                return page
        return {"url": url, "title": "Search", "text": "", "links": []}


class FakeClient:
    def __init__(self, answers):
        self.answers = list(answers)

    def write_json(self, *, prompt, schema, name, instructions="", tag=""):
        return Result(data=self.answers.pop(0), model="fake")


def _page(text, *links):
    return {"url": "x", "title": "Search", "text": text, "links": [{"href": h, "text": ""} for h in links]}


def test_search_name_cleans_register_name():
    assert lc.search_name({"name": "AKUR8"}) == "Akur8"
    assert lc.search_name({"name": "MATERA SAS"}) == "Matera"
    assert lc.search_name({"name": "SYF (FINANCE CONSEIL) (FINANCE CONSEIL)"}) == "Syf"
    assert lc.search_name({"name": "fifty-five"}) == "fifty-five"


def test_find_stops_at_first_office_manager():
    br = FakeBrowser({"Office%20Manager": _page("Taylor Example Current: Office Manager at AKUR8", ANA)})
    client = FakeClient([{"candidates": [{"name": "Taylor Example", "profile_url": ANA, "title": "Office Manager",
                                          "role": "office_manager", "evidence": "Current: Office Manager at AKUR8"}]}])
    acc = lc.find_on_linkedin(client, br, {"siren": "1", "name": "AKUR8"}, ROLES)
    assert acc["status"] == "complete" and acc["source"] == "linkedin" and br.pages == 1
    ct = research.primary(acc)
    assert ct["name"] == "Taylor Example" and ct["check"] == "linkedin" and ct["confirmed"]
    assert acc["linkedin_search"] == {**acc["linkedin_search"], "status": "found", "pages": 1}
    assert research.is_complete(acc, [r["id"] for r in ROLES])


def test_find_keeps_lower_priority_until_better_or_end():
    # 搜 Office Manager 只看到一个 HR（低优先级）→ 继续搜 Workplace（没有）→ 搜 People/HR 时停
    office = _page("Camille A. Current: Senior HR Manager at Amplitude Studios", CAMILLE)
    br = FakeBrowser({"Office%20Manager": office})
    hr = {"name": "Camille A.", "profile_url": CAMILLE, "title": "Senior HR Manager", "role": "people_hr",
          "evidence": "Current: Senior HR Manager at Amplitude Studios"}
    client = FakeClient([{"candidates": [hr]}, {"candidates": []}, {"candidates": []}])
    acc = lc.find_on_linkedin(client, br, {"siren": "2", "name": "AMPLITUDE STUDIOS"}, ROLES)
    assert acc["status"] == "complete" and br.pages == 3
    assert research.primary(acc)["abbreviated"]


def test_find_nothing_valid_is_no_contact():
    br = FakeBrowser({})
    ghost = {"name": "Ghost", "profile_url": "https://www.linkedin.com/in/ghost/", "title": "Office Manager",
             "role": "office_manager", "evidence": "Current: Office Manager at X"}
    client = FakeClient([{"candidates": [ghost]}] + [{"candidates": []}] * 3)
    acc = lc.find_on_linkedin(client, br, {"siren": "3", "name": "XYZ CONSEIL"}, ROLES)
    assert acc["status"] == "no_contact" and br.pages == 4
    assert acc["linkedin_search"]["status"] == "not_found" and len(acc["linkedin_search"]["queries"]) == 4


def test_web_contact_that_left_is_not_counted():
    acc = {"siren": "1", "status": "complete", "display_name": "Acme", "website": "", "primary_contact": 0, "source": "web",
           "contacts": [{"name": "Jane Doe", "title": "Office Manager", "role": "office_manager",
                         "source_url": "https://acme.fr/team", "check": "verified", "confirmed": False}]}
    page = _page("Jane Doe Current: CFO at Other\nPast: Office Manager at Acme", "https://www.linkedin.com/in/jane/")
    br = FakeBrowser({"Jane": page})
    client = FakeClient([{"profile_url": "https://www.linkedin.com/in/jane/", "status": "left", "current_title": "CFO",
                          "current_company": "Other", "evidence": "Current: CFO at Other"}])
    out = lc.check_account(client, br, {"siren": "1", "name": "ACME"}, acc, ROLES, allow_replace=False)
    assert out["linkedin_result"] == "left" and out["status"] == "no_contact" and br.pages == 1


# ---------- 顺序执行 / 分批 / 被拦 ----------

def _find(results):
    def f(s):
        r = results[s]
        if isinstance(r, Exception):
            raise r
        return {"siren": s, "status": r}
    return f


def test_sequential_target_and_batch_modes():
    order = [str(i) for i in range(50)]
    results = {s: "complete" if int(s) % 3 == 0 else "no_contact" for s in order}
    accounts = {}
    on = lambda s, a, e: accounts.__setitem__(s, a)  # noqa: E731
    rep = fill.run_fill(order, accounts, 10, 100, _find(results), concurrency=1, on_result=on)
    assert rep["reason"] == "target" and rep["completed_total"] == 10 and rep["tried"] == 28
    # 全部模式：不按家数停，每批 5 家
    rep2 = fill.run_fill(order, accounts, None, 5, _find(results), concurrency=1, on_result=on)
    assert rep2["reason"] == "max_tries" and rep2["tried"] == 5 and rep2["missing"] == 0
    assert rep2["pool_left"] == 50 - 28 - 5
    assert "17 not searched yet" in fill.summary(rep2)


def test_stop_on_blocked_keeps_company_for_next_time():
    order = ["a", "b", "c"]
    results = {"a": "complete", "b": lc.Blocked(lc.BLOCKED_PREFIX), "c": "complete"}
    accounts = {}
    rep = fill.run_fill(order, accounts, 10, 10, _find(results), concurrency=1,
                        on_result=lambda s, a, e: accounts.__setitem__(s, a), stop_on=(lc.Blocked,))
    assert rep["reason"] == "stopped" and rep["tried"] == 1 and "b" not in accounts
    assert rep["pool_left"] == 2 and rep["stopped"].startswith(lc.BLOCKED_PREFIX)


def test_role_query_or_and_searchable():
    q = lc.role_query({"label": "People / HR", "titles": ["Head of People", "HR", "Ressources humaines"]}, "FactSet")
    assert q == '("Head of People" OR HR OR "Ressources humaines") FactSet'
    assert lc.role_query({"label": "COO", "titles": ["COO"]}, "Akur8") == "COO Akur8"
    assert lc.searchable("Akur8") and lc.searchable("Six Financial Information France")
    assert not lc.searchable("55")
    assert not lc.searchable("Philippe Bobet, Dieudonne Mpouki Moussouki Et Thomas Denfer, Greffiers De Tribunal")


def test_unsearchable_name_opens_no_page():
    br = FakeBrowser({})
    acc = lc.find_on_linkedin(FakeClient([]), br, {"siren": "9", "name": "55 SAS"}, ROLES)
    assert br.pages == 0 and acc["status"] == "no_contact" and acc["linkedin_search"]["status"] == "unsearchable"


def test_brand_match_marks_existing_client():
    d = {"items": [{"name": "Greenly", "siren": ""}]}
    acc = {"siren": "878730647", "display_name": "Greenly", "status": "complete",
           "contacts": [{"name": "Svenja Stolpe", "linkedin": {"status": "current", "current_company": "",
                                                               "evidence": "Current: HR & Office Manager at Greenly"}}]}
    assert cl.mark_if_client(dict(acc), d)["status"] == "client"
    # 只有 LinkedIn 证据里的品牌名也认
    acc2 = dict(acc, display_name="Offspend")
    assert cl.mark_if_client(acc2, d)["client_match"] == "Greenly"
    # 离职的人「现在在 Greenly」不能让这家公司被当成 Greenly
    acc3 = {"siren": "1", "display_name": "Acme", "status": "complete",
            "contacts": [{"name": "X", "linkedin": {"status": "left", "evidence": "Current: CFO at Greenly"}}]}
    assert cl.mark_if_client(acc3, d)["status"] == "complete"
    pool = [{"siren": "878730647", "name": "OFFSPEND"}]
    assert cl.excluded_sirens(pool, {"items": []}, {"878730647": {"status": "client"}}) == ["878730647"]


def test_empty_new_role_is_skipped_in_search():
    # ③ 里刚新增、还没填名称和关键词的职位：不搜、不报错
    assert lc.role_query({"id": "role_x", "label": "", "titles": []}, "Akur8") == ""
    br = FakeBrowser({"Office%20Manager": _page("Taylor Example Current: Office Manager at AKUR8", ANA)})
    client = FakeClient([{"candidates": [{"name": "Taylor Example", "profile_url": ANA, "title": "Office Manager",
                                          "role": "office_manager", "evidence": "Current: Office Manager at AKUR8"}]}])
    roles = [{"id": "role_x", "label": "", "titles": []}] + ROLES
    acc = lc.find_on_linkedin(client, br, {"siren": "1", "name": "AKUR8"}, roles)
    assert acc["status"] == "complete" and br.pages == 1


def test_role_queries_split_long_keyword_lists():
    titles = ["Office Manager", "Happiness Manager", "Office & Facility Manager", "Services généraux",
              "Workplace Manager", "Facility Manager", "Head of Workplace", "Office & Operations Manager", "COO",
              "Head of Operations", "Directeur des opérations"]
    qs = lc.role_queries({"id": "p1", "label": "Workplace & Office Operations", "titles": titles}, "Akur8")
    assert len(qs) == 2 and qs[0].count(" OR ") == 5 and qs[1].count(" OR ") == 4
    assert qs[0].startswith('("Office Manager" OR') and qs[1].endswith(") Akur8")
    assert lc.role_queries({"id": "x", "label": "", "titles": []}, "Akur8") == []
    # 第一组就找到这个 persona 的人 → 不再搜第二组
    persona = {"id": "p1", "label": "Workplace & Office Operations", "titles": titles}
    br = FakeBrowser({"Office%20Manager": _page("Taylor Example Current: Office Manager at AKUR8", ANA)})
    client = FakeClient([{"candidates": [{"name": "Taylor Example", "profile_url": ANA, "title": "Office Manager",
                                          "role": "p1", "evidence": "Current: Office Manager at AKUR8"}]}])
    acc = lc.find_on_linkedin(client, br, {"siren": "1", "name": "AKUR8"}, [persona])
    assert acc["status"] == "complete" and br.pages == 1 and research.primary(acc)["role"] == "p1"
