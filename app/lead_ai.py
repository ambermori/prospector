"""④ 的 AI 调用（和行业有关的文字都来自 brand.json）：补充公司信息 / 补充联系人（gpt-6-sol + web search）、评估与分档（gpt-6-luna，两次，不打分）。

prompt 原文就是下面几个函数返回的字符串；请求和响应原样存在 data/raw/（llm.Client 自动存），④ 页面和导出报告
直接读出来展示。防编造：每条事实的 source_url 必须是这次调用真正看过的页面（Result.seen()），否则标 unverified，
不参与打分；身份对不上（match ≠ exact）的公司，除了被排除的候选以外什么都不留。
"""
import datetime
import json
import re
import time
from pathlib import Path

from app import brands, llm
from app.leads import ASSESSMENTS, DIMENSIONS
from app.research import check_of


def _size_text(lead: dict) -> str:
    return f"{lead.get('size_value') or '?'} {lead.get('size_unit') or ''}".strip()


# ---------- 日期核查 ----------
# 第一次评估时 prompt 里没有当天日期，AI 把名单里 "opened early 2026" 当成「即将开业」的未来窗口（实际已开业半年多）、
# 把 "renovated 2025" 当成最近 12 个月。所以日期由代码换算好，写进事实里，AI 只按这个结论判断 Buying timing。

_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MON_RE = r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_PART = {"early": (1, 4), "beginning of": (1, 3), "start of": (1, 3), "mid": (5, 8), "mid-": (5, 8),
         "late": (9, 12), "end of": (10, 12), "spring": (3, 5), "summer": (6, 8), "autumn": (9, 11), "fall": (9, 11)}
_UNDATED = re.compile(r"\b(recently|recent|newly|just)\b", re.IGNORECASE)


def _span(text: str):
    """在文字里找第一个日期，返回 (原文, 开始年月, 结束年月)；按精确程度依次试。"""
    t = text.lower()
    m = re.search(r"\b(20\d\d)-(\d\d)(?:-\d\d)?\b", t)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        return text[m.start():m.end()], (y, mo), (y, mo)
    m = re.search(_MON_RE + r"\s+(20\d\d)\b", t)
    if m:
        y, mo = int(m.group(2)), _MONTHS.index(m.group(1)) + 1
        return text[m.start():m.end()], (y, mo), (y, mo)
    m = re.search(r"\bq([1-4])\s*(20\d\d)\b", t)
    if m:
        q, y = int(m.group(1)), int(m.group(2))
        return text[m.start():m.end()], (y, 3 * q - 2), (y, 3 * q)
    m = re.search(r"\b(" + "|".join(re.escape(k) for k in _PART) + r")\s*(20\d\d)\b", t)
    if m:
        a, b = _PART[m.group(1)]
        y = int(m.group(2))
        return text[m.start():m.end()], (y, a), (y, b)
    m = re.search(r"\b(20\d\d)\b", t)
    if m:
        y = int(m.group(1))
        return text[m.start():m.end()], (y, 1), (y, 12)
    return None


def _mo(a: int, b: int) -> str:
    if a == b:
        return f"{a} month" + ("" if a == 1 else "s")
    return f"{a}–{b} months"


def date_check(text: str, as_of) -> dict:
    """把一段文字里的日期换算成「距 as_of 几个月、在不在最近 12 个月里」。没有日期但有 recently 之类 → undated；
    什么都没有 → None。window：within / partly / outside / future / undated。"""
    if not text:
        return None
    hit = _span(text)
    if not hit:
        u = _UNDATED.search(text)
        if not u:
            return None
        return {"phrase": u.group(0), "window": "undated",
                "note": f'date check: "{u.group(0)}" gives no date, so this is an undated event'}
    phrase, (y1, m1), (y2, m2) = hit
    now = as_of.year * 12 + as_of.month
    lo, hi = now - (y2 * 12 + m2), now - (y1 * 12 + m1)   # 最近 / 最早可能是几个月前
    label = (f"{_MONTHS[m1 - 1].title()} {y1}" if (y1, m1) == (y2, m2)
             else f"{_MONTHS[m1 - 1].title()}–{_MONTHS[m2 - 1].title()} {y1}")
    if lo < 0 and hi < 0:
        window, when = "future", f"{_mo(-hi, -lo)} after {as_of} (still in the future)"
    else:
        when = f"about {_mo(max(lo, 0), hi)} before {as_of} (already in the past)" if lo >= 0 \
            else f"between {hi} months ago and {-lo} months from now ({as_of} falls inside it)"
        window = "within" if hi <= 12 else ("partly" if lo <= 12 else "outside")
    tail = {"within": "within the last 12 months", "partly": "only partly within the last 12 months",
            "outside": "more than 12 months ago", "future": "not happened yet"}[window]
    return {"phrase": phrase, "label": label, "months_ago": [lo, hi], "window": window,
            "note": f'date check: "{phrase}" = {label}, {when}; {tail}'}


_FUTURE_WORDS = re.compile(r"\b(scheduled|upcoming|will open|to open|before (the )?launch|pre-launch|ahead of (the )?"
                           r"opening|before (it|they) open)", re.IGNORECASE)


def timing_flags(a: dict, facts: list) -> list:
    """代码复查 AI 的 Buying timing：Strong 却没有一条引用事实在最近 12 个月里；或者把已经过去的事件说成将来。
    只记录，不改 AI 的结论。"""
    t = a.get("timing") or {}
    by_id = {f["id"]: f for f in facts}
    cited = [by_id[i] for s in t.get("positives") or [] for i in s.get("fact_ids") or [] if i in by_id]
    flags = []
    if t.get("assessment") == "Strong" and not any((f.get("date") or {}).get("window") == "within" for f in cited):
        flags.append("Buying timing is Strong, but no cited fact is dated within the last 12 months")
    for s in t.get("positives") or []:
        past = [i for i in s.get("fact_ids") or [] if (by_id.get(i, {}).get("date") or {}).get("window")
                in ("within", "partly", "outside")]
        if past and _FUTURE_WORDS.search(s.get("signal") or ""):
            flags.append(f"Timing signal describes a past event ({', '.join(past)}) as upcoming: \"{s['signal']}\"")
    return flags


# ---------- ① 补充公司信息 ----------

def enrich_prompt(lead: dict) -> str:
    extra = ""
    b = brands.load()
    reg = brands.is_siren(lead.get("siren"))
    if reg:
        extra += f"\n- Official register: {lead.get('legal_name', '')}, SIREN {lead['siren']}"
    if lead.get("industry"):
        extra += f"\n- Industry (official register): {lead['industry']} (NAF {lead.get('naf', '')})"
    same = (" A company whose SIREN matches the official register line above is the same organisation, even if its"
            " registered name differs from the brand name.") if reg else ""
    units = list(dict.fromkeys(brands.units(b).values())) or ["employees"]
    unit_text = units[0] if len(units) == 1 else ", ".join(units[:-1]) + " or " + units[-1]
    return f"""You are enriching a B2B sales lead for {brands.who(b)}.

Lead, from the list we were given (unverified):
- Name: {lead['name']}
- Segment: {lead['segment']}
- Size: {_size_text(lead)}
- Location: {lead['location']}
- Current {b['vendor_label']} (from the list): {lead.get('vendor') or 'Unknown'}
- Notes (from the list): {lead.get('notes') or '-'}{extra}

Step 1 - identity. Search for this exact organisation. It is a match only if the name matches (ignoring {b['identity_ignore']})
AND it is located in {lead['location']}. A business with a similar name, or the same
name elsewhere, is NOT a match: put it in rejected_candidates with its URL and the reason. If there is no match, set
match = "none", leave every other field empty, and do not copy anything from a namesake.{same}

Step 2 - only if matched, find:
a) official website and LinkedIn company page;
b) size as stated on a page ({unit_text});
c) positioning in one sentence (what they are, who they serve, price level);
d) events in the last 24 months: {b['events']} -
   with the date;
e) current {b['setup_label']}, only if a page says it ({b['setup_examples']}).

Rules: never invent. Every fact needs source_url = the exact page that states it; if you did not open a page that
states it, return null. Prefer {b['source_hints']}. Write in English."""


def enrich_schema() -> dict:
    s, n = llm.s_str, lambda d=None: llm.s_str(nullable=True, desc=d)
    return llm.s_obj({
        "match": llm.s_enum(["exact", "possible", "none"]),
        "match_evidence": n("why this is (or is not) the same organisation"),
        "match_source_url": n(),
        "rejected_candidates": llm.s_arr(llm.s_obj({
            "name": s(), "location": n(), "url": n(), "reason": s()})),
        "website": n("official homepage URL"), "website_source_url": n(),
        "linkedin_url": n("LinkedIn company page URL"),
        "size_value": llm.s_int(nullable=True),
        "size_unit": llm.s_enum(list(dict.fromkeys(["employees", *brands.units().values()])), nullable=True),
        "size_source_url": n(),
        "positioning": n(), "positioning_source_url": n(),
        "events": llm.s_arr(llm.s_obj({"what": s(), "date": n(), "source_url": n()})),
        "current_setup": n(), "current_setup_source_url": n(),
    })


def _fact(value, url, seen, **extra) -> dict:
    url = llm.clean_display_url(url or "")
    return {"value": value, "source_url": url, "check": check_of(url, value, seen), **extra}


def apply_enrich(d: dict, seen: set) -> dict:
    """模型输出 → lead["enrich"]。match ≠ exact 时不留任何事实（possible 的保留但打分不用）。"""
    rejected = [{"name": x.get("name") or "", "location": x.get("location") or "",
                 "url": llm.clean_display_url(x.get("url") or ""), "reason": x.get("reason") or "",
                 "check": check_of(llm.clean_display_url(x.get("url") or ""), x.get("name"), seen)}
                for x in d.get("rejected_candidates") or []]
    match = d.get("match") or "none"
    out = {"match": match, "evidence": _fact(d.get("match_evidence"), d.get("match_source_url"), seen),
           "rejected": rejected}
    if match == "none":
        return out
    website = llm.clean_display_url(d.get("website") or "")
    li = llm.clean_display_url(d.get("linkedin_url") or "")
    out.update({
        "website": _fact(website or None, d.get("website_source_url") or website, seen),
        "linkedin": _fact(li or None, li, seen),
        "size": _fact(d.get("size_value"), d.get("size_source_url"), seen, unit=d.get("size_unit")),
        "positioning": _fact(d.get("positioning"), d.get("positioning_source_url"), seen),
        "events": [_fact(e.get("what"), e.get("source_url"), seen, date=e.get("date") or "")
                   for e in d.get("events") or [] if e.get("what")],
        "current_setup": _fact(d.get("current_setup"), d.get("current_setup_source_url"), seen),
    })
    return out


def enrich_account(client: "llm.Client", lead: dict, prices: dict) -> tuple:
    r = client.search_json(prompt=enrich_prompt(lead), schema=enrich_schema(), name="lead_enrich",
                           tag=f"lead_enrich_{lead['id']}")
    return apply_enrich(r.data or {}, r.seen()), _call("enrich", r, prices)


def _call(kind: str, r: "llm.Result", prices: dict) -> dict:
    return {"kind": kind, "at": time.strftime("%Y-%m-%d %H:%M"), "raw": Path(r.raw_path).name, "model": r.model,
            "usd": round(llm.result_cost(r, prices), 4), "searches": r.searches, "seconds": r.seconds,
            "queries": r.queries[:20], "sources": len(set(r.sources))}


# ---------- ② 补充联系人（只给 A 档、身份核实过的） ----------

def contacts_prompt(lead: dict) -> str:
    e = lead.get("enrich") or {}
    site = ((e.get("website") or {}).get("value") if e.get("match") == "exact" else "") or "unknown"
    b = brands.load()
    return f"""Find who decides on {b['decision_topic']} at {lead['name']} ({lead['segment']}, {lead['location']}, website {site}).
Roles by segment, best first:
{b['decision_roles']}
Return up to 3 people who currently hold the role: name, title, public LinkedIn URL if one appears, email ONLY if it
is published on a page (never guess an email pattern), and source_url = the page that shows their name and title at
this organisation. Also return a generic contact (contact@ / reception email, phone) if published, with source_url.
Never invent; same organisation only (same name and location)."""


def contacts_schema() -> dict:
    n = lambda: llm.s_str(nullable=True)  # noqa: E731
    return llm.s_obj({
        "people": llm.s_arr(llm.s_obj({
            "name": llm.s_str(), "title": llm.s_str(),
            "decision_maker": llm.s_bool("true if the role is in the list above"),
            "linkedin_url": n(), "email": n(), "source_url": n()})),
        "generic_email": n(), "generic_phone": n(), "generic_source_url": n(),
        "notes": n(),
    })


def apply_contacts(d: dict, seen: set) -> dict:
    people = []
    for p in d.get("people") or []:
        url = llm.clean_display_url(p.get("source_url") or "")
        chk = check_of(url, p.get("name"), seen)
        people.append({"name": p.get("name") or "", "title": p.get("title") or "",
                       "decision_maker": bool(p.get("decision_maker")),
                       "linkedin_url": llm.clean_display_url(p.get("linkedin_url") or ""),
                       # 邮箱只在来源页核对过时保留（prompt 已要求只收公开写着的，绝不猜）
                       "email": (p.get("email") or "") if chk == "verified" else "",
                       "source_url": url, "check": chk})
    gurl = llm.clean_display_url(d.get("generic_source_url") or "")
    g = {"email": d.get("generic_email") or "", "phone": d.get("generic_phone") or "", "source_url": gurl}
    g["check"] = check_of(gurl, g["email"] or g["phone"], seen)
    return {"people": people, "generic": g, "notes": d.get("notes") or "", "at": time.strftime("%Y-%m-%d %H:%M")}


def find_contacts(client: "llm.Client", lead: dict, prices: dict) -> tuple:
    r = client.search_json(prompt=contacts_prompt(lead), schema=contacts_schema(), name="lead_contacts",
                           tag=f"lead_contacts_{lead['id']}")
    return apply_contacts(r.data or {}, r.seen()), _call("contacts", r, prices)


# ---------- ③ 评估与分档（整组一起，两次调用，不打分） ----------

def lead_facts(lead: dict, as_of=None) -> list:
    """给评估用的事实，带编号和来源类型：list = 名单给的（没核实）；register = 官方登记；web = 网页核实过的
    （只用身份核实过的 match = exact）。名单备注和网页动态里的日期附上 date_check 的结论（as_of 默认今天）。"""
    as_of = as_of or datetime.date.today()
    facts = []

    def add(kind, text, source, dated=None):
        f = {"id": f"F{len(facts) + 1}", "kind": kind, "fact": text, "source": source}
        d = date_check(dated, as_of) if dated else None
        if d:
            f["fact"] += f" [{d['note']}]"
            f["date"] = {k: d[k] for k in ("phrase", "window", "months_ago") if k in d}
        facts.append(f)

    b = brands.load()
    src = lead.get("source") or ""
    if brands.is_siren(lead.get("siren")):
        if lead.get("size_label"):
            add("register", f"Headcount: {lead['size_label']} employees (INSEE {lead.get('size_year', '')})", src)
        if lead.get("industry"):
            add("register", f"Industry: {lead['industry']} (NAF {lead.get('naf', '')})", src)
        add("register", f"Location: {lead['location']}", src)
    else:
        add("list", f"Segment: {lead['segment']}; size: {_size_text(lead)}", src)
        add("list", f"Location: {lead['location']}", src)
        if lead.get("vendor"):
            add("list", f"Current {b['vendor_label']}: {lead['vendor']}", src)
        if lead.get("notes"):
            add("list", f"Notes: {lead['notes']}", src, dated=lead["notes"])
    e = lead.get("enrich") or {}
    if e.get("match") == "exact":
        for key, label in (("positioning", "Positioning"), ("current_setup", f"Current {b['setup_label']}"), ("size", "Size stated online")):
            f = e.get(key) or {}
            if f.get("value") and f.get("check") == "verified":
                v = f"{f['value']} {f.get('unit') or ''}".strip() if key == "size" else f["value"]
                add("web", f"{label}: {v}", f["source_url"])
        for ev in e.get("events") or []:
            if ev.get("check") == "verified":
                add("web", f"Event ({ev.get('date') or 'date unknown'}): {ev['value']}", ev["source_url"],
                    dated=ev.get("date") or ev["value"])
    return facts


def _web_note(lead: dict) -> str:
    e = lead.get("enrich")
    if not e:
        return "not searched yet"
    if e.get("match") == "exact":
        return "identity verified online; facts marked web come from pages the search actually opened"
    return "web search found no verifiable organisation with this name at this location; only list facts are available"


def _facts_for_prompt(facts: list) -> list:
    return [{k: f[k] for k in ("id", "kind", "fact", "source")} for f in facts]


def assess_prompt(leads: list, as_of=None) -> str:
    as_of = as_of or datetime.date.today()
    b = brands.load()
    sfacts = "\n".join(f"[{f['id']}] {f['text']} - {f['url']}" for f in b["facts"]) or "(none listed)"
    rows = [{"id": x["id"], "name": x["name"], "segment": x["segment"], "web_enrichment": _web_note(x),
             "facts": _facts_for_prompt(lead_facts(x, as_of))} for x in leads]
    return f"""You are a B2B sales research assistant for {brands.who(b)}. Assess each lead below on four dimensions, using ONLY the facts
listed for it. This is evidence-based qualitative judgment: do not give numerical scores or weights.
Today is {as_of.isoformat()}. Judge every date against today: an event that already happened is in the past.

Dimensions:
{b['dim_rules']}

For each dimension give: assessment (Strong / Moderate / Weak / Unknown), positives, negatives, gaps. Leave
negatives empty if there is no negative evidence - do not invent one. Each positive / negative cites the fact ids it
rests on and says whether it is a stated fact or your inference. Do not use the same fact as an advantage in two
dimensions unless it supports a genuinely different conclusion. Facts of kind "list" come from the lead list we were
given and are not independently verified; "register" is the official French company register; "web" was verified on
the cited page.
Also give data confidence (High / Medium / Low) with one sentence: how much of the picture rests on verified
sources vs list data vs inference.
Use the same standard for every lead.

{b['name']} facts:
{sfacts}

Leads and facts:
{json.dumps(rows, ensure_ascii=False, indent=1)}"""


def assess_schema() -> dict:
    sig = llm.s_obj({"signal": llm.s_str(), "fact_ids": llm.s_arr(llm.s_str()),
                     "kind": llm.s_enum(["fact", "inference"])})
    dim = llm.s_obj({"assessment": llm.s_enum(list(ASSESSMENTS)), "positives": llm.s_arr(sig),
                     "negatives": llm.s_arr(sig), "gaps": llm.s_arr(llm.s_str())})
    return llm.s_obj({"leads": llm.s_arr(llm.s_obj({
        "id": llm.s_str(), **{k: dim for k in DIMENSIONS},
        "confidence": llm.s_enum(["High", "Medium", "Low"]), "confidence_reason": llm.s_str()}))})


def prioritize_prompt(leads: list, assessed: dict, as_of=None) -> str:
    as_of = as_of or datetime.date.today()
    rows = [{"id": x["id"], "name": x["name"], "segment": x["segment"], "size": _size_text(x),
             **{k: assessed[x["id"]][k] for k in (*DIMENSIONS, "confidence", "confidence_reason")}}
            for x in leads if x["id"] in assessed]
    b = brands.load()
    return f"""Below are the assessments of all {len(rows)} leads for {b['name'].rstrip('.')}. Assign each an
overall priority, applying these definitions the same way to every lead. Today is {as_of.isoformat()}: a dated event that
already happened is not an upcoming window.
{b['tier_rules']}
These tiers are relative sales-resource priority, not predicted conversion. Never put a lead in C only because
information is missing. Review all leads together before deciding; explain borderline decisions.
For each lead: tier, rationale (1-2 sentences), strongest positive signal, main risk or information gap, recommended
next action, borderline note (empty if not borderline). Then list the 3-5 leads to start with and why.

Assessments:
{json.dumps(rows, ensure_ascii=False, indent=1)}"""


def prioritize_schema() -> dict:
    return llm.s_obj({
        "leads": llm.s_arr(llm.s_obj({
            "id": llm.s_str(), "tier": llm.s_enum(["A", "B", "C"]), "rationale": llm.s_str(),
            "strongest_positive": llm.s_str(), "main_risk_or_gap": llm.s_str(), "next_action": llm.s_str(),
            "borderline_note": llm.s_str()})),
        "start_with": llm.s_arr(llm.s_obj({"id": llm.s_str(), "reason": llm.s_str()})),
    })


def _clean_dim(d: dict, ids: set) -> dict:
    """只留引用了真实存在的事实编号；编错的编号记下来（bad_refs），界面和报告里能看到。"""
    out = {"assessment": d.get("assessment") or "Unknown", "gaps": [g for g in d.get("gaps") or [] if g], "bad_refs": []}
    for side in ("positives", "negatives"):
        out[side] = []
        for s in d.get(side) or []:
            refs = [f for f in s.get("fact_ids") or [] if f in ids]
            out["bad_refs"] += [f for f in s.get("fact_ids") or [] if f not in ids and not f.startswith("S")]
            out[side].append({"signal": s.get("signal") or "", "fact_ids": refs, "kind": s.get("kind") or "inference"})
    return out


def assess_and_prioritize(client: "llm.Client", leads: list, prices: dict, tag: str, say=print) -> tuple:
    """返回 ({id: assess}, start_with, [评估 call, 分档 call])。两次都整组一起跑，输出长，超时放宽到 600 秒。"""
    client.s = {**client.s, "timeout": max(int(client.s.get("timeout", 240)), 600)}
    at = time.strftime("%Y-%m-%d %H:%M")
    as_of = datetime.date.today()
    facts = {x["id"]: lead_facts(x, as_of) for x in leads}
    r1 = client.write_json(prompt=assess_prompt(leads, as_of), schema=assess_schema(), name="lead_assess",
                           tag=f"lead_assess_{tag}")
    assessed = {}
    for x in (r1.data or {}).get("leads") or []:
        if x.get("id") in facts:
            ids = {f["id"] for f in facts[x["id"]]}
            assessed[x["id"]] = {**{k: _clean_dim(x.get(k) or {}, ids) for k in DIMENSIONS},
                                 "confidence": x.get("confidence") or "Low",
                                 "confidence_reason": x.get("confidence_reason") or ""}
    say(f"Assessed: {len(assessed)}/{len(leads)} (${llm.result_cost(r1, prices):.3f})")
    for i, a in assessed.items():
        a["time_flags"] = timing_flags(a, facts[i])
    r2 = client.write_json(prompt=prioritize_prompt(leads, assessed, as_of), schema=prioritize_schema(),
                           name="lead_prioritize", tag=f"lead_prioritize_{tag}")
    out = {}
    for x in (r2.data or {}).get("leads") or []:
        if x.get("id") in assessed:
            out[x["id"]] = {**assessed[x["id"]], **{k: x.get(k) or "" for k in (
                "tier", "rationale", "strongest_positive", "main_risk_or_gap", "next_action", "borderline_note")},
                "facts": facts[x["id"]], "at": at}
    start = [s for s in (r2.data or {}).get("start_with") or [] if s.get("id") in out]
    say(f"Prioritised: {len(out)}/{len(assessed)} (${llm.result_cost(r2, prices):.3f})")
    return out, start, [_call("assess", r1, prices), _call("prioritize", r2, prices)]


# ---------- 读原始记录（④「Prompt 与输出」和导出报告用） ----------

def read_call(raw) -> dict:
    """品牌目录 raw/ 里一次调用的原样请求和输出；raw 是文件名，读不了返回 None。"""
    p = brands.raw_dir() / Path(raw or "").name
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        if brands.load().get("is_demo") and isinstance(d.get("demo_record"), dict):
            return d["demo_record"]
        r = llm.parse_response(d.get("response") or {})
    except (ValueError, OSError, llm.LLMError):
        return None
    req = d.get("request") or {}
    return {"model": req.get("model"), "prompt": req.get("input"), "instructions": req.get("instructions", ""),
            "tools": req.get("tools") or [], "schema": ((req.get("text") or {}).get("format") or {}).get("schema"),
            "output": r.text, "queries": r.queries, "sources": sorted(set(r.sources))[:200], "citations": r.citations}
