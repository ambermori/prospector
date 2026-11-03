"""LinkedIn 核查的流程（假浏览器 + 假模型，不开网页、不调 API）。"""
from app import fill, linkedin_check as lc, research
from sample_data import ROLES
from app.llm import Result

COMPANY = {"siren": "1", "name": "A2 CONSULTING"}
SOPHIE = "https://www.linkedin.com/in/prospector-test-contact-a/"
ANA = "https://www.linkedin.com/in/prospector-test-contact-b/"


def _acc():
    return {"siren": "1", "status": "complete", "display_name": "A2 Consulting", "website": "https://a2-consulting.fr",
            "primary_contact": 0,
            "contacts": [{"name": "Alex Example", "title": "Office Manager", "role": "office_manager",
                          "source_url": "https://rocketreach.co/x", "check": "verified", "confirmed": False}]}


class FakeBrowser:
    def __init__(self):
        self.urls = []
        self.pages = 0

    def read(self, url):
        self.urls.append(url)
        self.pages += 1
        if "details/experience" in url:
            return {"url": url, "title": "x", "text": "Experience\nOffice Manager\nA2 Consulting\nNov 2022 - Present",
                    "links": [{"href": SOPHIE, "text": ""}]}
        if "office%20manager" in url.lower() or "office%20manager" in url:
            return {"url": url, "title": "Search", "text": "Taylor Example Current: Office Manager at A2",
                    "links": [{"href": ANA + "en/", "text": "Taylor Example"}]}
        return {"url": url, "title": "Search", "text": "Alex EXAMPLE\nCurrent: Office Manager at A2 Consulting\nCurrent: HR at Other",
                "links": [{"href": SOPHIE + "en/", "text": "Alex"}]}


class FakeClient:
    """按 tag 依次返回预设的 data。"""

    def __init__(self, **answers):
        self.answers = {k: list(v) for k, v in answers.items()}

    def write_json(self, *, prompt, schema, name, instructions="", tag=""):
        return Result(data=self.answers[tag].pop(0), model="fake")


def test_current_from_search_result():
    client = FakeClient(li_person=[{"profile_url": SOPHIE, "status": "current", "current_title": "Office Manager",
                                    "current_company": "A2 Consulting", "evidence": "Current: Office Manager at A2 Consulting"}])
    br = FakeBrowser()
    acc = lc.check_account(client, br, COMPANY, _acc(), ROLES)
    ct = research.primary(acc)
    assert acc["linkedin_result"] == "current" and acc["status"] == "complete"
    assert ct["confirmed"] and ct["check"] == "linkedin" and ct["linkedin"]["url"] == SOPHIE
    assert br.pages == 1  # 搜索结果里就看得到现职，不用再开主页


def test_unclear_opens_experience_page():
    client = FakeClient(li_person=[{"profile_url": SOPHIE + "en/", "status": "unclear", "current_title": None,
                                    "current_company": None, "evidence": None}],
                        li_experience=[{"status": "current", "current_title": "Office Manager",
                                        "current_company": "A2 Consulting", "evidence": "Nov 2022 - Present"}])
    br = FakeBrowser()
    acc = lc.check_account(client, br, COMPANY, _acc(), ROLES)
    assert acc["linkedin_result"] == "current" and br.pages == 2
    assert br.urls[1] == SOPHIE + "details/experience/"
    assert research.primary(acc)["linkedin"]["method"] == "experience"


def test_left_then_replaced_by_current_employee():
    client = FakeClient(
        li_person=[{"profile_url": SOPHIE, "status": "left", "current_title": "HR", "current_company": "Other",
                    "evidence": "Current: HR at Other"}],
        li_candidates=[{"candidates": [{"name": "Taylor Example", "profile_url": ANA, "title": "Office Manager",
                                        "role": "office_manager", "evidence": "Current: Office Manager at A2"}]}])
    acc = lc.check_account(client, FakeBrowser(), COMPANY, _acc(), ROLES)
    ct = research.primary(acc)
    assert acc["linkedin_result"] == "replaced" and acc["status"] == "complete"
    assert ct["name"] == "Taylor Example" and ct["replaces"] == "Alex Example" and ct["source_url"] == ANA
    assert acc["contacts"][0]["linkedin"]["status"] == "left"
    assert research.is_complete(acc, [r["id"] for r in ROLES])


def test_no_replacement_means_not_complete():
    client = FakeClient(li_person=[{"profile_url": None, "status": "not_found", "current_title": None,
                                    "current_company": None, "evidence": None}],
                        li_candidates=[{"candidates": []}] * 4)
    br = FakeBrowser()
    acc = lc.check_account(client, br, COMPANY, _acc(), ROLES)
    assert acc["linkedin_result"] == "failed" and acc["status"] == "no_contact"
    assert br.pages == 5  # 1 次找人 + 4 个职位各搜一次
    assert fill.completed_count({"1": acc}) == 0


def test_model_link_not_on_page_is_rejected():
    client = FakeClient(li_person=[{"profile_url": "https://www.linkedin.com/in/made-up/", "status": "current",
                                    "current_title": "Office Manager", "current_company": "A2", "evidence": "x"}],
                        li_candidates=[{"candidates": [{"name": "Ghost", "profile_url": "https://www.linkedin.com/in/ghost/",
                                                        "title": "Office Manager", "role": "office_manager",
                                                        "evidence": "x"}]}] * 4)
    acc = lc.check_account(client, FakeBrowser(), COMPANY, _acc(), ROLES)
    assert acc["linkedin_result"] == "failed"


def test_helpers():
    assert lc.canonical_profile(SOPHIE + "en/?trk=x") == SOPHIE
    assert lc.canonical_profile("https://example.com") == ""
    assert lc.is_blocked("https://www.linkedin.com/checkpoint/challenge", "")
    assert lc.is_blocked("https://www.linkedin.com/feed/", "Security Verification | LinkedIn")
    assert not lc.is_blocked("https://www.linkedin.com/search/results/people/", "Search | LinkedIn")
    a = _acc()
    assert lc.needs_check(a)
    a["contacts"][0]["confirmed"] = True
    assert not lc.needs_check(a)
    assert lc.company_names(COMPANY, _acc()) == ["A2 Consulting", "a2-consulting"]


def test_full_name_from_abbreviation():
    assert lc.full_name("Camille A.", ["Marina Cabley", "Camille Andrin"]) == ("Camille Andrin", False)
    assert lc.full_name("Camille A.", ["Marina Cabley"]) == ("Camille A.", True)
    assert lc.full_name("Taylor Example", []) == ("Taylor Example", False)


def test_evidence_not_on_page_is_not_trusted():
    client = FakeClient(li_person=[{"profile_url": SOPHIE, "status": "current", "current_title": "Office Manager",
                                    "current_company": "A2", "evidence": "Current: CEO at A2 Consulting"}],
                        li_experience=[{"status": "current", "current_title": "Office Manager",
                                        "current_company": "A2 Consulting", "evidence": "Nov 2022 - Present"}])
    br = FakeBrowser()
    acc = lc.check_account(client, br, COMPANY, _acc(), ROLES)
    assert acc["linkedin_result"] == "current" and br.pages == 2  # 没信搜索页的说法，去看了工作经历页
