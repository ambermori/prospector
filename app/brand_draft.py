"""Brand 页的「Draft from website (AI)」：读官网，起草品牌资料。只回填表单，用户确认保存后才生效。

事实的来源必须是这次搜索真正打开过的页面，对不上的不要。③ 的模板不起草（模板由用户自己写）。
"""
import re
from urllib.parse import urlparse

from app import brands, llm


def domain_of(url: str) -> str:
    url = (url or "").strip()
    host = urlparse(url if "//" in url else "https://" + url).netloc.lower()
    return host.removeprefix("www.")


def draft_schema() -> dict:
    s = llm.s_str
    return llm.s_obj({
        "name": s(desc="the brand's public name"),
        "offer": s(desc="one clause that follows the brand name: what it sells and to whom, e.g. 'a French company that ...'"),
        "facts": llm.s_arr(llm.s_obj({"text": s(desc="one concrete, quotable fact; numbers exactly as published"),
                                      "source_url": s(desc="the exact page that states it")})),
        "vendor_label": s(desc="what a prospect's current supplier is called, 2-3 words, e.g. 'payroll vendor'"),
        "setup_label": s(desc="what a prospect's current solution is called, 2-3 words, e.g. 'payroll setup'"),
        "setup_examples": s(desc="examples of a current solution a web page might mention"),
        "events": s(desc="comma-separated company events that could trigger a purchase of this offer"),
        "decision_topic": s(desc="what the buyer decides on, e.g. 'the payroll supplier'"),
        "decision_roles": s(desc="one line: '- Company: role, role, role', best first"),
        "personas": llm.s_arr(llm.s_obj({"name": s(), "titles": llm.s_arr(s(), desc="LinkedIn job-title keywords")})),
        "dim_rules": s(desc="the rewritten four-dimension criteria"),
    })


def draft_prompt(website: str) -> str:
    return f"""Read the website {website} and draft a sales-prospecting profile for this brand. Write in English.

Use only what its pages say. Facts must be things a sales rep could safely quote (products, terms, prices, proof, named
clients), each with the exact page that states it; leave out anything you did not see on a page.

Also propose who buys this offer: 2-4 buyer personas with LinkedIn job-title keywords (include local-language
titles where the brand sells), and the events that could trigger a purchase.

Finally, adapt these four assessment dimensions to this offer. Keep the same four numbered dimensions, the Strong / Moderate /
Weak / Unknown vocabulary, the "unknown is a gap, not a negative" rule and the whole "Dates:" paragraph unchanged. Make the
definitions of Strong and Weak specific to this offer, citing fact ids S1, S2... (numbered in the order of your facts) where
a fact supports them:

{brands.GENERIC_DIM_RULES}"""


def apply_draft(d: dict, seen: set) -> dict:
    """模型输出 → 表单字段。来源对不上的事实丢掉（dropped 给界面显示）。"""
    facts, dropped = [], 0
    for f in d.get("facts") or []:
        url = llm.clean_display_url(f.get("source_url") or "")
        if (f.get("text") or "").strip() and url and llm.normalize_url(url) in seen:
            text = re.sub(r"^\s*\[?S\d+\]?[.:)\s-]*", "", f["text"]).strip()   # 模型有时自己带编号
            facts.append({"id": f"S{len(facts) + 1}", "text": text, "url": url})
        else:
            dropped += 1
    out = {k: (d.get(k) or "").strip() for k in ("name", "offer", "vendor_label", "setup_label", "setup_examples", "events",
                                                 "decision_topic", "decision_roles", "dim_rules")}
    out = {k: v for k, v in out.items() if v}
    out["facts"] = facts
    return {"brand": out, "personas": d.get("personas") or [], "dropped": dropped}


def draft(client: "llm.Client", website: str) -> dict:
    r = client.search_json(prompt=draft_prompt(website), schema=draft_schema(), name="brand_draft",
                           allowed_domains=[domain_of(website)], tag="brand_draft")
    return apply_draft(r.data or {}, r.seen())
