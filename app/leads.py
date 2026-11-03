"""④ 线索分档：线索存取、导入、执行状态、排序。全部纯函数（AI 调用在 app/lead_ai.py）。

两组线索（数据里的键名沿用 mock / real）：
- mock：界面上叫 Lead list，粘贴 / 导入 .xlsx .csv 的线索名单；品牌目录有 seed_leads.json 时可以一键恢复；
- real：② 里有联系人的真实公司（基本信息每次从 campaign 现算，这里只存 AI 补充 / 评估的结果，按 SIREN）。

2026-10-10 改版（用户和 ChatGPT 讨论后定）：不打分、不加权、不换算规模。AI 按 4 个维度（商业潜力 / 替换机会 /
购买时机 / ICP 匹配）写亮点、缺点、缺口和定性判断（Strong / Moderate / Weak / Unknown），再整组统一分 A / B / C
（lead_ai.assess_and_prioritize）。能不能联系上不参与分档，是单独的执行状态（status，代码按规则判断）。
"""
import csv
import io
import json
import re
import unicodedata

from app import brands


def _path():
    return brands.path("leads.json")


DIMENSIONS = ("potential", "switching", "timing", "fit")
DIM_LABELS = {"potential": "Commercial potential", "switching": "Switching opportunity", "timing": "Buying timing",
              "fit": "ICP fit"}
DIM_EN = {"potential": "Commercial potential", "switching": "Switching opportunity", "timing": "Buying timing",
          "fit": "ICP fit"}
ASSESSMENTS = ("Strong", "Moderate", "Weak", "Unknown")
STATUS_EN = {"ready": "Outreach-ready", "contacts": "Needs contact enrichment", "research": "Needs account research"}
STATUS_LABELS = {"ready": "Outreach-ready", "contacts": "Needs contact enrichment", "research": "Needs account research"}

STORED = ("enrich", "contacts", "assess", "calls")  # 每条线索上 AI 产生的字段（real 只存这些）


class LeadsError(Exception):
    pass


def _lead(i, name, segment, size, location, vendor, notes, source) -> dict:
    return {"id": f"m{i:02d}", "name": name, "segment": segment, "size_value": size, "size_unit": brands.units().get(segment, "employees"),
            "location": location, "vendor": vendor, "notes": notes, "source": source}


def has_seed() -> bool:
    return brands.path("seed_leads.json").is_file()


def seed() -> list:
    """品牌目录的 seed_leads.json：{"source": "...", "rows": [[名称, 类型, 规模, 地点, 当前供应商, 备注], …]}；没有就是空名单。"""
    try:
        d = json.loads(brands.path("seed_leads.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [_lead(i, *row, d.get("source", "")) for i, row in enumerate(d["rows"], 1)]


def empty() -> dict:
    # assess_calls[which] = [评估那次, 分档那次]；start_with[which] = [{id, reason}]；assess_rules[which] = 评估时标准的 hash
    return {"mock": seed(), "real": {}, "assess_calls": {}, "start_with": {}, "assess_rules": {}}


def _fill(d: dict) -> dict:
    """旧版的 settings / score_calls / 每条线索的 ai（打分）直接丢掉。"""
    out = empty()
    out.update({k: v for k, v in (d or {}).items() if k in out})
    for x in out["mock"]:
        x.pop("ai", None)
    for x in out["real"].values():
        x.pop("ai", None)
    return out


def load(path=None) -> dict:
    path = path or _path()
    try:
        return _fill(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return empty()


def save(d: dict, path=None) -> dict:
    path = path or _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    d = _fill(d)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    return d


# ---------- 真实公司（② 有联系人的）→ 线索 ----------

def real_leads(accounts: list, pool: dict, stored: dict, company_name, area: str = "") -> list:
    """accounts：② 里有联系人的公司；pool：siren → 登记信息；company_name(acc) → LinkedIn 上的公司名；area：查询地区（公司没有城市时用）。"""
    out = []
    segment = brands.load()["segments"][0]["name"]
    for a in accounts:
        c = pool.get(a["siren"]) or {}
        lo = re.match(r"\d+", c.get("size_label") or "")
        ct = _primary(a)
        li = ct.get("linkedin") or {}
        arr = c.get("arrondissement")
        reg = brands.is_siren(a["siren"])
        out.append({
            "id": a["siren"], "name": company_name(a), "segment": segment,
            "size_value": int(lo.group(0)) if lo else None, "size_unit": "employees",
            "size_label": c.get("size_label") or "", "size_year": c.get("size_year") or "",
            "location": f"Paris {arr}e" if arr else (c.get("city") or area), "vendor": "Unknown", "notes": "",
            "industry": c.get("division_label_en") or "", "naf": c.get("naf") or "",
            "legal_name": c.get("name") or "", "siren": a["siren"],
            "source": f"https://annuaire-entreprises.data.gouv.fr/entreprise/{a['siren']}" if reg else "imported company list",
            "known_contact": {"name": ct.get("name", ""), "title": li.get("current_title") or ct.get("title", ""),
                              "url": li.get("url") or ct.get("source_url", ""),
                              "verified": li.get("status") == "current" or bool(ct.get("confirmed"))},
            **{k: v for k, v in (stored.get(a["siren"]) or {}).items() if k in STORED},
        })
    return out


def _primary(a: dict) -> dict:
    i = a.get("primary_contact", -1)
    cs = a.get("contacts") or []
    return cs[i] if 0 <= i < len(cs) else {}


# ---------- 执行状态（不参与分档） ----------

def identity_verified(lead: dict) -> bool:
    return (lead.get("enrich") or {}).get("match") == "exact"


def contact_of(lead: dict) -> dict:
    """核实过的具名决策人：② 在 LinkedIn 上确认在职的，或「补充联系人」找到且来源核对过的。没有返回 {}。"""
    kc = lead.get("known_contact") or {}
    if kc.get("name") and kc.get("verified"):
        return {"name": kc["name"], "title": kc.get("title", ""), "url": kc.get("url", ""), "via": "linkedin"}
    for p in (lead.get("contacts") or {}).get("people") or []:
        if p.get("name") and p.get("check") == "verified" and p.get("decision_maker"):
            return {"name": p["name"], "title": p.get("title", ""), "url": p.get("source_url", ""),
                    "email": p.get("email", ""), "via": "web"}
    return {}


def status(lead: dict) -> str:
    """research = 身份没核实（名单上这家在网上找不到对得上的）；ready = 有核实过的具名决策人；contacts = 还要补联系人。"""
    if not identity_verified(lead):
        return "research"
    return "ready" if contact_of(lead) else "contacts"


def tier(lead: dict) -> str:
    return ((lead.get("assess") or {}).get("tier") or "").upper()


def ranked(rows: list, start_with: list = ()) -> list:
    """A → B → C → 没分档；同档里「先联系」的在前（按它的顺序），其余按名单顺序。"""
    first = {x["id"]: i for i, x in enumerate(start_with or [])}
    order = {"A": 0, "B": 1, "C": 2}
    out = [{**x, "status": status(x), "start": x["id"] in first} for x in rows]
    idx = {x["id"]: i for i, x in enumerate(rows)}
    return sorted(out, key=lambda x: (order.get(tier(x), 3), first.get(x["id"], 10 ** 6), idx[x["id"]]))


# ---------- 导入（粘贴的表格 / .csv / .xlsx） ----------

_COLS = {"name": ("company name", "company", "name", "nom"), "segment": ("segment", "type"),
         "size": ("size", "taille"), "location": ("location", "city", "ville", "localisation"),
         "vendor": ("current vendor", "vendor", "fournisseur"), "notes": ("notes", "note", "comment")}


def _plain(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


def _segment(s: str) -> str:
    """表格里写的类型 → 品牌已有的类型（比第一个词，不分大小写和重音）；对不上就照表格写的留着，没写才用默认。"""
    names = [x["name"] for x in brands.load()["segments"]]
    plain = _plain(s)
    for n in names:
        if _plain(n).split()[0] in plain:
            return n
    return (s or "").strip() or names[0]


def _size(s: str) -> int:
    m = re.search(r"\d[\d\s.,]*", str(s or ""))
    return int(re.sub(r"\D", "", m.group(0))) if m else 0


def parse_rows(rows: list) -> list:
    """rows：二维列表，第一行是表头。返回线索列表（id m01…）。"""
    rows = [[str(c or "").strip() for c in r] for r in rows if any(str(c or "").strip() for c in r)]
    if len(rows) < 2:
        raise LeadsError("Need a header row and at least one data row")
    head = [h.lower() for h in rows[0]]
    idx = {}
    for key, names in _COLS.items():
        for n in names:
            if n in head:
                idx[key] = head.index(n)
                break
    if "name" not in idx:
        raise LeadsError("No company-name column (Company Name) in the header row")
    out = []
    for r in rows[1:]:
        get = lambda k: r[idx[k]] if k in idx and idx[k] < len(r) else ""  # noqa: E731
        if not get("name"):
            continue
        seg = _segment(get("segment"))
        out.append(_lead(len(out) + 1, get("name"), seg, _size(get("size")), get("location"),
                         get("vendor") or "Unknown", get("notes"), "imported lead list"))
    if not out:
        raise LeadsError("No usable rows")
    return out


def parse_text(text: str) -> list:
    text = (text or "").strip()
    if not text:
        raise LeadsError("Nothing to import")
    return parse_rows(_split(text))


def _split(text: str) -> list:
    delim = "\t" if "\t" in text else ("," if text.count(",") >= text.count(";") else ";")
    return list(csv.reader(io.StringIO(text), delimiter=delim))


def read_table(path: str) -> list:
    """.xlsx / .csv / 带分隔符的文本 → 二维表（① 导入公司也用）。"""
    p = str(path)
    if p.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        ws = load_workbook(p, read_only=True, data_only=True).active
        return [list(r) for r in ws.iter_rows(values_only=True)]
    with open(p, encoding="utf-8-sig") as f:
        return _split(f.read())


def read_file(path: str) -> list:
    return parse_rows(read_table(path))
