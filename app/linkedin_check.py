"""LinkedIn 核查：确认联系人现在还在这家公司；离职了（或 LinkedIn 上找不到）就在 LinkedIn 上找一个在职的人顶替。

用户 2026-10-09 明确选的「全自动、放慢速度」：借用 job_filter（岗位筛选）LinkedIn 平台已经登录的 Edge（调试端口 9334），
Playwright connect_over_cdp 接管（连接写法照抄 job_desc_collector/app/fetcher.py）。每个页面之间随机等 5–10 秒，
一次最多打开 N 个页面，碰到登录 / 验证页立即停下并把 Edge 提到前台让用户处理。

页面不靠 DOM 选择器解析（LinkedIn 常改版）：取 <main> 的 innerText + 页面上的 /in/ 链接，交给写作模型按 schema 判断。
模型给的主页链接必须是页面上真的有的（防编造）。

每家：
1. 人员搜索「姓名 公司」→ 搜索结果里有「Current: … at <这家公司>」就算在职（不用再开页面）；
2. 找到人但看不出现职 → 打开 /details/experience/ 读工作经历；
3. 离职 / 找不到 / 看不清 → 按职位优先级搜「职位 公司」，取结果里写着在这家公司现任的人。
实测（2026-10-09）：搜索结果页的文字里就有「Current: Office Manager at A2 Consulting」这种行。
"""
import copy
import random
import re
import subprocess
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from app import llm

EDGE_PATH = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PORT = 9334
PROFILE_DIR = Path(__file__).resolve().parents[2] / "job_filter" / "data" / "linkedin" / "edge_profile"
EDGE_RENDER_FLAGS = ["--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
                     "--disable-background-timer-throttling"]
LOGIN_PARTS = ("/login", "/authwall", "/checkpoint", "/uas/", "/signup")
SECURITY_TITLES = ("security verification", "vérification de sécurité", "sign in", "s'identifier", "sign up")
DELAY = (5.0, 10.0)
TEXT_LIMIT = 9000

READ_PAGE_JS = """() => {
    const main = document.querySelector('main') || document.body;
    const links = [];
    const seen = new Set();
    for (const a of document.querySelectorAll('a[href*="/in/"]')) {
        const href = a.href.split('?')[0];
        if (seen.has(href)) continue;
        seen.add(href);
        links.push({href, text: (a.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 140)});
    }
    return {url: location.href, title: document.title, text: main.innerText, links};
}"""


BLOCKED_PREFIX = "LinkedIn asks for a login or security check"  # api.py 按这个前缀判断要不要报错


class Blocked(Exception):
    """LinkedIn 要求登录 / 验证：停下来让用户处理。"""


class BudgetExhausted(Exception):
    pass


# ---------- 纯函数 ----------

def canonical_profile(url: str) -> str:
    """https://www.linkedin.com/in/sophie-renard-954a60105/en/?x → https://www.linkedin.com/in/sophie-renard-954a60105/"""
    m = re.search(r"linkedin\.com/in/([^/?#]+)", url or "")
    return f"https://www.linkedin.com/in/{m.group(1)}/" if m else ""


def is_blocked(url: str, title: str) -> bool:
    u, t = (url or "").lower(), (title or "").lower()
    return any(p in u for p in LOGIN_PARTS) or any(t.startswith(x) for x in SECURITY_TITLES)


def company_names(company: dict, acc: dict) -> list:
    names = [acc.get("display_name") or "", company.get("name") or ""]
    dom = llm.domain_of(acc.get("website") or "")
    if dom:
        names.append(dom.split(".")[0])
    out = []
    for n in names:
        n = n.strip()
        if n and n.lower() not in [x.lower() for x in out]:
            out.append(n)
    return out


_ABBREV = re.compile(r"^(\S+)\s+([A-ZÀ-Ý])\.?$")


def full_name(name: str, known: list) -> tuple:
    """LinkedIn 对三度以外的人只显示「Camille A.」。如果已知联系人里有名字相同、姓氏首字母相同的
    （网页搜索时找到的 Camille Andrin），就用全名。返回 (名字, 是否只有首字母)。"""
    m = _ABBREV.match((name or "").strip())
    if not m:
        return name, False
    first, initial = m.group(1).lower(), m.group(2).upper()
    for k in known:
        parts = (k or "").split()
        if len(parts) >= 2 and parts[0].lower() == first and parts[-1][:1].upper() == initial:
            return k, False
    return name, True


def search_url(keywords: str) -> str:
    return "https://www.linkedin.com/search/results/people/?keywords=" + quote(keywords)


def experience_url(profile: str) -> str:
    return canonical_profile(profile) + "details/experience/"


def on_page(evidence: str, page: dict) -> bool:
    """模型引用的依据必须是页面上原样出现的文字（2026-10-09 实测 17 条全部原样出现；这里防万一）。"""
    norm = lambda s: re.sub(r"\s+", " ", s or "").strip().lower()  # noqa: E731
    return bool(evidence) and norm(evidence) in norm(page.get("text"))


def valid_link(url: str, page: dict) -> str:
    """模型挑的主页必须在页面链接里出现过，否则当没挑到。"""
    c = canonical_profile(url)
    return c if c and c in {canonical_profile(x["href"]) for x in page.get("links") or []} else ""


# ---------- 模型判断 ----------

PERSON_SCHEMA = llm.s_obj({
    "profile_url": llm.s_str(nullable=True, desc="the /in/ link of this exact person from LINKS, or null"),
    "status": llm.s_enum(["current", "left", "unclear", "not_found"]),
    "current_title": llm.s_str(nullable=True),
    "current_company": llm.s_str(nullable=True),
    "evidence": llm.s_str(nullable=True, desc="the exact line from the page that supports the status"),
})

EXPERIENCE_SCHEMA = llm.s_obj({
    "status": llm.s_enum(["current", "left", "unclear"]),
    "current_title": llm.s_str(nullable=True, desc="title at the target company if current, else the person's current title"),
    "current_company": llm.s_str(nullable=True),
    "evidence": llm.s_str(nullable=True, desc="the exact lines from the page (title, company, dates)"),
})


def candidates_schema(role_ids: list) -> dict:
    return llm.s_obj({"candidates": llm.s_arr(llm.s_obj({
        "name": llm.s_str(),
        "profile_url": llm.s_str(desc="their /in/ link from LINKS"),
        "title": llm.s_str(desc="their current title at the target company"),
        "role": llm.s_enum(role_ids + ["other"]),
        "evidence": llm.s_str(desc="the exact 'Current: ... at ...' line"),
    }))})


INSTRUCTIONS = """You read LinkedIn pages for a B2B sales team and answer strictly from the page text given.
Never guess. A person counts as currently at a company only if the page explicitly shows a current position there
(e.g. a line "Current: <title> at <company>", or an experience entry at that company whose dates end in
"Present" / "aujourd'hui" / "Aujourd'hui"). Company names may differ in case or legal suffix (AKUR8 = Akur8 = Akur8 SAS).
Copy evidence lines exactly as they appear."""


def _page_block(page: dict) -> str:
    links = "\n".join(f"- {canonical_profile(x['href'])} | {x['text']}" for x in page.get("links") or []
                      if canonical_profile(x["href"]))
    return f"PAGE TEXT:\n{(page.get('text') or '')[:TEXT_LIMIT]}\n\nLINKS:\n{links or '(none)'}"


def judge_person(client, page: dict, name: str, title: str, companies: list):
    prompt = (f"Target person: {name} (was listed as: {title})\nTarget company: {' / '.join(companies)}\n\n"
              f"This is a LinkedIn people search for that name and company. Find this exact person (same name). "
              f"status: current = the result shows a current position at the target company; left = it shows a "
              f"current position at another company and nothing current at the target; unclear = the person is there "
              f"but the result does not show where they work now; not_found = no result is this person.\n\n"
              + _page_block(page))
    return client.write_json(prompt=prompt, schema=PERSON_SCHEMA, instructions=INSTRUCTIONS, name="li_person",
                             tag="li_person")


def judge_experience(client, page: dict, name: str, companies: list):
    prompt = (f"Person: {name}\nTarget company: {' / '.join(companies)}\n\nThis is the person's LinkedIn experience "
              f"page. Is the person currently working at the target company?\n\n" + _page_block(page))
    return client.write_json(prompt=prompt, schema=EXPERIENCE_SCHEMA, instructions=INSTRUCTIONS, name="li_experience",
                             tag="li_experience")


ROLE_RULES = """How to map a title to a role id (each role id is a persona with its own keyword list; be strict;
when in doubt use "other"):
- pick the role whose keywords best describe what the person actually does inside the company; the person's job must
  BE that function (running the office / general services / workplace, people & HR, finance / procurement, or
  company-level operations), not just contain a similar word.
- operations: only company-level operations (COO, Head of Operations, Directeur des opérations, Office & Operations
  Manager). NOT customer, client, sales, data, IT, marketing, product, trading or "business" operations, and NOT
  Chief of Staff.
- finance and procurement (CFO, DAF, finance managers, procurement / purchasing managers, acheteurs) go to the role
  whose keywords contain them.
- HR: HR / People / Talent / Ressources humaines managers, HR business partners and HR generalists; NOT recruiters
  working for clients, and NOT payroll-only roles.
- office: an executive or office assistant counts only if the title also says office management."""


def judge_candidates(client, page: dict, companies: list, roles: list):
    role_lines = "\n".join(f"- {r['id']} ({r['label']}): {', '.join(r.get('titles') or [r['label']])}" for r in roles)
    prompt = (f"Target company: {' / '.join(companies)}\nRoles we want (any of these):\n{role_lines}\n\n{ROLE_RULES}\n\n"
              f"This is a LinkedIn people search. List only people whose result explicitly shows a CURRENT position at "
              f"the target company (a 'Current: ... at <company>' line, or a headline '... at <company>' together with "
              f"no other current employer). Map each to a role id, or 'other'. Return [] if none.\n\n"
              + _page_block(page))
    return client.write_json(prompt=prompt, schema=candidates_schema([r["id"] for r in roles]),
                             instructions=INSTRUCTIONS, name="li_candidates", tag="li_candidates")


# ---------- 浏览器 ----------

def _port_up() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=2):
            return True
    except Exception:
        return False


def ensure_edge(wait_seconds: int = 40) -> None:
    if _port_up():
        return
    subprocess.Popen([EDGE_PATH, f"--remote-debugging-port={PORT}", f"--user-data-dir={PROFILE_DIR}", "--no-first-run",
                      "--no-default-browser-check", *EDGE_RENDER_FLAGS, "https://www.linkedin.com/feed/"],
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if _port_up():
            return
        time.sleep(1)
    raise RuntimeError("The Edge used for LinkedIn started but its debugging port is not reachable; wait a moment and try again")


class Browser:
    """在调用方线程里用（Playwright 同步 API 只能在一个线程里用）。用完 close()：只关自己开的标签页，不关 Edge。"""

    def __init__(self, max_pages: int, cancel=None, say=print):
        from playwright.sync_api import sync_playwright

        ensure_edge()
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
        if not self._browser.contexts:
            raise RuntimeError("No usable browser window in Edge")
        self._page = self._browser.contexts[0].new_page()
        self.max_pages = max_pages
        self.pages = 0
        self.cancel = cancel
        self.say = say
        self._last = 0.0

    def read(self, url: str) -> dict:
        if self.pages >= self.max_pages:
            raise BudgetExhausted()
        wait = random.uniform(*DELAY) - (time.time() - self._last)
        if self._last and wait > 0:
            end = time.time() + wait
            while time.time() < end:
                if self.cancel is not None and self.cancel.is_set():
                    raise BudgetExhausted()
                time.sleep(0.3)
        self.pages += 1
        self._page.goto(url, wait_until="domcontentloaded", timeout=45000)
        self._page.wait_for_timeout(random.randint(3500, 5500))  # 搜索结果是异步渲染的
        data = self._page.evaluate(READ_PAGE_JS)
        self._last = time.time()
        if is_blocked(data.get("url"), data.get("title")):
            try:
                self._page.bring_to_front()
            except Exception:
                pass
            self._page = None  # 留着这个标签页给用户处理
            raise Blocked(BLOCKED_PREFIX + ": sort it out in the Edge window that opened, then click Search LinkedIn again")
        return data

    def close(self):
        try:
            if self._page is not None:
                self._page.close()
        except Exception:
            pass
        try:
            self._pw.stop()  # 只断开连接，不关用户看得到的 Edge
        except Exception:
            pass


# ---------- 一家 ----------

def _linkedin_info(status, url, title, company, evidence, method):
    return {"status": status, "url": url, "current_title": title or "", "current_company": company or "",
            "evidence": evidence or "", "method": method, "checked_at": datetime.now().strftime("%Y-%m-%d")}


def _contact_from(c: dict, names: list, known: list) -> dict:
    name, abbreviated = full_name(c["name"], known)
    return {"name": name, "abbreviated": abbreviated, "linkedin_name": c["name"], "title": c["title"],
            "role": c["role"], "source_url": c["profile_url"], "check": "linkedin", "via_linkedin": True,
            "confirmed": True,
            "linkedin": _linkedin_info("current", c["profile_url"], c["title"], names[0], c["evidence"], "search")}


def role_search(client, br: "Browser", names: list, roles: list, note, skip_urls=(), known=()) -> tuple:
    """按 persona 优先级逐个搜「(<关键词> OR …) <公司>」（关键词多于 8 个分几组搜），只收页面上写着在这家公司现任的人。
    搜到当前 persona 或更高优先级的人就停（低优先级的先留着）。返回 (联系人列表，最优的在前；搜过的关键词)。"""
    role_ids = [r["id"] for r in roles]
    found, queries = {}, []
    for i, r in enumerate(roles):
        for q in role_queries(r, names[0]):  # 没名称也没关键词的 persona 没有查询，跳过
            queries.append(q)
            page = br.read(search_url(q))
            cands = note(judge_candidates(client, page, names, roles)).get("candidates") or []
            for c in cands:
                url = valid_link(c.get("profile_url", ""), page)
                if (url and url not in skip_urls and url not in found and c.get("role") in role_ids
                        and c.get("name") and on_page(c.get("evidence"), page)):
                    found[url] = c | {"profile_url": url}
            if found and min(role_ids.index(c["role"]) for c in found.values()) <= i:
                break
        if found and min(role_ids.index(c["role"]) for c in found.values()) <= i:
            break
    ranked = sorted(found.values(), key=lambda c: role_ids.index(c["role"]))
    return [_contact_from(c, names, list(known)) for c in ranked], queries


def role_query(role: dict, company: str) -> str:
    """一个职位一次搜索：把它所有关键词用 OR 连起来（LinkedIn 人员搜索支持布尔）。
    2026-10-10 实测：只搜「Head of People FactSet France」找不到人，
    「(RH OR HR OR "Human Resources" OR "Ressources humaines" OR People) FactSet」搜出了 Responsable ressources humaines。"""
    terms = [t.strip() for t in (role.get("titles") or [role.get("label") or ""]) if t.strip()][:8]
    if not terms:
        return ""
    terms = [f'"{t}"' if " " in t else t for t in terms]
    return (f"({' OR '.join(terms)}) {company}" if len(terms) > 1 else f"{terms[0]} {company}")


MAX_TERMS = 8


def role_queries(role: dict, company: str) -> list:
    """关键词多于 MAX_TERMS 个时均分成几组，每组一次搜索（11 个 → 6 + 5）。"""
    terms = [t.strip() for t in (role.get("titles") or [role.get("label") or ""]) if t.strip()]
    if not terms:
        return []
    n = -(-len(terms) // MAX_TERMS)
    size = -(-len(terms) // n)
    return [role_query({"titles": terms[k:k + size]}, company) for k in range(0, len(terms), size)]


def searchable(name: str) -> bool:
    """太短（「55」）或像一串人名（法院书记员事务所）的名字在 LinkedIn 上搜不出东西，白费页面。"""
    words = name.split()
    return len(name.replace(" ", "")) >= 3 and not name.isdigit() and len(words) <= 6 and name.count(",") < 2


def search_name(company: dict) -> str:
    """登记名 → LinkedIn 上搜得到的名字：去掉括号里的别名和公司形式（「AKUR8」「MATERA SAS」→ Akur8 / Matera）。"""
    name = (company.get("name") or "").split(" (")[0]
    name = re.sub(r"\b(SAS|SASU|SA|SARL|EURL|SNC|SE|SCS|SCA)\b\.?", " ", name, flags=re.IGNORECASE)
    name = re.sub(r"\s+", " ", name).strip(" -,")
    return name.title() if name.isupper() else name


def find_on_linkedin(client, br: "Browser", company: dict, roles: list, usage=None) -> dict:
    """在 LinkedIn 上直接找这家公司的首要联系人（② 页的主流程）。返回 account；status = complete / no_contact。"""
    def note(r):
        if usage:
            usage(r)
        return r.data or {}

    sname = search_name(company)
    names = [sname] + ([company["name"]] if company.get("name") and company["name"].lower() != sname.lower() else [])
    pages_before = br.pages
    if searchable(sname):
        contacts, queries = role_search(client, br, names, roles, note)
    else:
        contacts, queries = [], []
    return {
        "siren": company["siren"], "display_name": sname, "website": "", "contacts": contacts,
        "primary_contact": 0 if contacts else -1, "status": "complete" if contacts else "no_contact",
        "source": "linkedin", "notes": "", "error": "",
        "linkedin_search": {"status": "found" if contacts else ("not_found" if queries else "unsearchable"),
                            "queries": queries,
                            "pages": br.pages - pages_before, "at": datetime.now().strftime("%Y-%m-%d %H:%M")},
    }


def check_account(client, br: Browser, company: dict, acc: dict, roles: list, usage=None,
                  allow_replace: bool = True) -> dict:
    """返回更新后的 account（新 dict）和结果：acc["linkedin_result"] = current / replaced / failed / unconfirmed。"""
    acc = copy.deepcopy(acc)
    names = company_names(company, acc)
    role_ids = [r["id"] for r in roles]
    idx = acc.get("primary_contact", -1)
    contacts = acc.setdefault("contacts", [])
    ct = contacts[idx] if 0 <= idx < len(contacts) else {}

    def note(r):
        if usage:
            usage(r)
        return r.data or {}

    status = "not_found"
    if ct.get("name"):
        page = br.read(search_url(f"{ct['name']} {names[0]}"))
        d = note(judge_person(client, page, ct["name"], ct.get("title", ""), names))
        url = valid_link(d.get("profile_url") or "", page)
        status = d.get("status") or "not_found"
        if status in ("current", "left") and not on_page(d.get("evidence"), page):
            status = "unclear"  # 依据不在页面上，不信，去看工作经历页
        if url and status == "unclear":
            exp = br.read(experience_url(url))
            d2 = note(judge_experience(client, exp, ct["name"], names))
            status, d = d2.get("status") or "unclear", d2
            if status in ("current", "left") and not on_page(d.get("evidence"), exp):
                status = "unclear"
            method = "experience"
        else:
            method = "search"
        if not url and status != "not_found":
            status = "not_found"
        ct["linkedin"] = _linkedin_info(status, url, d.get("current_title"), d.get("current_company"),
                                        d.get("evidence"), method)
        if status == "current":
            ct["confirmed"] = True
            ct["check"] = "linkedin"
            if d.get("current_title"):
                ct["title"] = d["current_title"]
            acc["linkedin_result"] = "current"
            acc["status"] = "complete"
            return acc

    if not allow_replace:
        # 网页补充来的联系人：LinkedIn 上职位搜索已经做过、没找到人，这里不再重复。
        # LinkedIn 明确显示已离职的不算；找不到 / 看不清的保留网页来源（界面上标「LinkedIn 未确认」）
        if status == "left":
            acc["linkedin_result"] = "left"
            acc["status"] = "no_contact"
            acc["notes"] = (acc.get("notes", "") + " LinkedIn shows the web-sourced contact has left.").strip()
        else:
            acc["linkedin_result"] = "unconfirmed"
        return acc

    # 换人：按职位优先级搜「职位 公司」
    tried_urls = {canonical_profile((x.get("linkedin") or {}).get("url", "")) for x in contacts}
    found, _queries = role_search(client, br, names, roles, note, tried_urls, [x.get("name", "") for x in contacts])
    if found:
        best = found[0]
        best["replaces"] = ct.get("name", "")
        contacts.append(best)
        acc["primary_contact"] = len(contacts) - 1
        acc["linkedin_result"] = "replaced"
        acc["status"] = "complete"
        return acc

    acc["linkedin_result"] = "failed"
    acc["status"] = "no_contact"
    acc["notes"] = (acc.get("notes", "") + " LinkedIn check: "
                    + {"left": "contact has left", "not_found": "contact not found on LinkedIn",
                       "unclear": "could not confirm current employer"}.get(status, status)
                    + "; no current replacement found.").strip()
    return acc


def needs_check(acc: dict) -> bool:
    if acc.get("status") != "complete" or acc.get("removed"):
        return False
    i = acc.get("primary_contact", -1)
    cs = acc.get("contacts") or []
    ct = cs[i] if 0 <= i < len(cs) else {}
    return not ct.get("linkedin") and not ct.get("confirmed")
