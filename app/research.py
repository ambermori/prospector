"""给池子里的一家公司找官网 + 具名联系人（gpt-6-sol + web search）。规模和地址已经是官方数据，不再让 AI 查。

防编造：联系人的 source_url 必须出现在这次调用真正看过的页面里（Result.seen()）才算 verified；
给了但对不上 = unverified；没给 = missing。只有「有名字 + verified + 职位在优先列表里」才算完成一家。
联系人不自动抓 LinkedIn（服务条款禁止）；搜索结果里出现的公开 LinkedIn 页可以当来源，界面上再让用户人工确认。
"""
import re
from pathlib import Path
import unicodedata

from app import brands, llm

CHECK_OK = ("verified", "manual", "linkedin")  # linkedin = LinkedIn 上确认在职（app/linkedin_check.py）

_LEGAL = re.compile(r"\b(sas|sasu|sa|sarl|group|groupe|france|paris|inc|ltd|gmbh|the)\b")


def norm_name(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = _LEGAL.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def check_of(url, value, seen: set) -> str:
    if value in (None, "", []) or not url:
        return "missing"
    return "verified" if llm.normalize_url(url) in seen else "unverified"


def contact_schema(roles: list) -> dict:
    ids = [r["id"] for r in roles] + ["other"]
    return llm.s_obj({
        "display_name": llm.s_str(desc="the name the company uses publicly (brand), e.g. 'Doctolib' not 'DOCTOLIB SAS'"),
        "website": llm.s_str(nullable=True, desc="official homepage URL"),
        "website_source_url": llm.s_str(nullable=True),
        "contacts": llm.s_arr(llm.s_obj({
            "name": llm.s_str(nullable=True),
            "title": llm.s_str(desc="job title only"),
            "role": llm.s_enum(ids),
            "source_url": llm.s_str(nullable=True, desc="exact page where this person and title appear"),
        })),
        "notes": llm.s_str(nullable=True),
    })


def contact_prompt(c: dict, roles: list) -> str:
    role_lines = "\n".join(f"  {i}. {r['id']}: {', '.join(r.get('titles') or [r['label']])}" for i, r in enumerate(roles, 1))
    execs = "; ".join(f"{e['name']} ({e['role']})" for e in c.get("executives") or []) or "unknown"
    b = brands.load()
    reg = brands.is_siren(c.get("siren"))
    company = (f"Company (official register): {c['name']} — SIREN {c['siren']}" if reg
               else f"Company: {c['name']}" + (f", website {c['website']}" if c.get("website") else ""))
    activity = (f"Activity (NAF {c.get('naf')}): {c.get('division_label', '')}; headcount {c.get('size_label')} employees ({c.get('size_year')})"
                if reg else f"Activity: {c.get('division_label_en') or 'unknown'}; headcount {c.get('size_label') or 'unknown'}")
    same = "same SIREN / address" if reg else "same name / location"
    return f"""Find the right person to contact about {b['decision_topic']} at this company ({brands.who(b)} is reaching out).

{company}
Office: {c.get('site_address') or c.get('hq_address')}
{activity}
Registered executives: {execs}

1. Its official website and the public brand name.
2. Named people currently holding one of these roles at THIS company, in priority order:
{role_lines}
   Look at the company website (team / about / careers pages), press articles, Welcome to the Jungle, and public
   professional profiles that appear in search results. Return up to 4 people, best match first.

Rules: never invent a name, title or URL. Each person needs the source_url of the exact page that shows their name
and title at this company; if you cannot find one, do not list that person. Make sure it is the same company
({same}), not a namesake. Write titles and notes in English."""


def find_contact(client: "llm.Client", c: dict, roles: list, prices: dict) -> dict:
    """返回这家公司的调研结果（新 dict），status = complete / no_contact。网络或接口错误抛 LLMError。"""
    r = client.search_json(prompt=contact_prompt(c, roles), schema=contact_schema(roles), name="contact",
                           tag=f"contact_{norm_name(c['name'])[:30]}")
    return apply_result(c, r.data or {}, r.seen(), roles, {
        "input_tokens": r.input_tokens, "output_tokens": r.output_tokens, "searches": r.searches,
        "seconds": r.seconds, "usd": llm.result_cost(r, prices), "raw": Path(r.raw_path).name})


def _src(obj: dict) -> str:
    return llm.clean_display_url(obj.get("source_url") or (obj.get("_cited") or [""])[0] or "")


def apply_result(c: dict, d: dict, seen: set, roles: list, cost: dict) -> dict:
    role_ids = [r["id"] for r in roles]
    contacts = []
    for x in d.get("contacts") or []:
        name = (x.get("name") or "").strip()
        url = _src(x)
        contacts.append({"name": name, "title": (x.get("title") or "").strip(), "role": x.get("role") or "other",
                         "source_url": url, "check": check_of(url, name, seen),
                         "via_linkedin": "linkedin.com" in url, "confirmed": False})
    website = llm.clean_display_url(d.get("website") or "")
    acc = {
        "siren": c["siren"],
        "display_name": (d.get("display_name") or "").strip() or c["name"],
        "website": website,
        "website_check": check_of(llm.clean_display_url(d.get("website_source_url") or website), website, seen)
        if website else "missing",
        "contacts": contacts,
        "notes": d.get("notes") or "",
        "cost": cost,
        "error": "",
    }
    acc["primary_contact"] = pick_primary(contacts, role_ids)
    acc["status"] = "complete" if is_complete(acc, role_ids) else "no_contact"
    return acc


def _usable(ct: dict, role_ids: list) -> bool:
    return bool(ct.get("name")) and (ct.get("check") in CHECK_OK or ct.get("confirmed")) and ct.get("role") in role_ids


def pick_primary(contacts: list, role_ids: list) -> int:
    """优先：能用的（具名 + 已核对 + 职位在列表里）→ 职位优先级 → 原顺序。没有联系人返回 -1。"""
    if not contacts:
        return -1

    def rank(i):
        ct = contacts[i]
        pr = role_ids.index(ct["role"]) if ct.get("role") in role_ids else len(role_ids)
        li = (ct.get("linkedin") or {}).get("status")
        return (0 if _usable(ct, role_ids) else 1, 0 if li == "current" else 1, 1 if li in ("left", "not_found") else 0,
                0 if ct.get("name") else 1, pr, i)
    return min(range(len(contacts)), key=rank)


def primary(acc: dict) -> dict:
    i = acc.get("primary_contact", -1)
    cs = acc.get("contacts") or []
    return cs[i] if 0 <= i < len(cs) else {}


def is_complete(acc: dict, role_ids: list) -> bool:
    return _usable(primary(acc), role_ids)
