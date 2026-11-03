"""公司池：法国官方企业登记（Annuaire des entreprises 的公开 API，数据来自 INSEE Sirene / RNE）。

    GET https://recherche-entreprises.api.gouv.fr/search
    免费、无需 key；每秒最多 7 次请求；每页最多 25 条。（2026-10-09 实测）

查询条件（每个品牌存在 settings 里）：省份代码（空 = 全法国）+ 员工数区间 + NAF 大类（空 = 全部）+ 本地再去掉的行业大类；
固定条件：在营业、不是协会。默认只要 PME（独立中型企业）：不加这个条件时，前面全是大集团的子公司 / 分店网络
（实测一页 25 家里 21 家 ETI/GE）。法国以外的公司走 ① 的 Import companies（parse_import）。

员工数区间、地址都是官方数据，不需要 AI 猜。parse_* 是纯函数，测试喂 tests/fixtures/registry_page.json。
"""
import hashlib
import re
import time

import requests

from app import brands

API = "https://recherche-entreprises.api.gouv.fr/search"
PER_PAGE = 25
MIN_INTERVAL = 0.2  # 5 次/秒，低于官方上限 7

# INSEE 员工数区间（顺序 = 从小到大）
SIZE_LABELS = {"01": "1–2", "02": "3–5", "03": "6–9", "11": "10–19", "12": "20–49", "21": "50–99", "22": "100–199",
               "31": "200–249", "32": "250–499", "41": "500–999", "42": "1,000–1,999", "51": "2,000–4,999",
               "52": "5,000–9,999", "53": "10,000+"}
# NAF 大类
SECTIONS = {"A": "Agriculture", "B": "Mining", "C": "Manufacturing", "D": "Energy", "E": "Water & waste", "F": "Construction",
            "G": "Retail & wholesale", "H": "Transport & logistics", "I": "Hotels & restaurants", "J": "Information & communication",
            "K": "Finance & insurance", "L": "Real estate", "M": "Professional & scientific services",
            "N": "Admin & support services", "O": "Public administration", "P": "Education", "Q": "Health & social work",
            "R": "Arts & recreation", "S": "Other services"}

DIVISION_LABELS_EN = {
    "58": "Publishing", "59": "Film / music production", "60": "Broadcasting", "61": "Telecommunications",
    "62": "Software / IT services", "63": "Information services", "64": "Financial services", "65": "Insurance",
    "66": "Brokerage / asset management", "68": "Real estate", "69": "Legal / accounting", "70": "Management consulting",
    "71": "Architecture / engineering", "72": "Research", "73": "Advertising / market research",
    "74": "Design / professional services", "75": "Veterinary", "77": "Rental and leasing", "78": "Temp staffing",
    "79": "Travel agencies", "80": "Security", "81": "Cleaning / facility services", "82": "Office support / call centres",
}
DIVISION_LABELS = DIVISION_LABELS_EN  # 界面也全英文（2026-10-11），pool[].division_label 存的是英文

_ROLE_SKIP = re.compile(r"commissaire aux comptes", re.IGNORECASE)


class RegistryError(Exception):
    pass


def area_label(departments) -> str:
    """查询地区的显示名。"""
    deps = list(departments or [])
    if not deps:
        return "France"
    return "Paris" if deps == ["75"] else "department " + ", ".join(deps) if len(deps) == 1 else "departments " + ", ".join(deps)


def build_params(size_codes, include_groups: bool, departments=("75",), sections=()) -> dict:
    p = {
        "tranche_effectif_salarie": ",".join(size_codes),
        "etat_administratif": "A",
        "est_association": "false",
        "per_page": PER_PAGE,
    }
    if departments:
        p["departement"] = ",".join(departments)
        p["limite_matching_etablissements"] = 5
    if sections:
        p["section_activite_principale"] = ",".join(sections)
    if not include_groups:
        p["categorie_entreprise"] = "PME"
    return p


def _arrondissement(cp: str) -> str:
    if cp and cp.startswith("75") and len(cp) == 5:
        n = int(cp[3:]) if cp[3:].isdigit() else 0
        if n == 116:
            return "16"
        if 1 <= n <= 20:
            return str(n)
    return ""


def _title(s: str) -> str:
    """「JEAN-PIERRE DUPONT」→「Jean-Pierre Dupont」"""
    return re.sub(r"[A-Za-zÀ-ÿ]+", lambda m: m.group(0).capitalize(), (s or "").lower()) if s else ""


def _in_area(cp: str, departments) -> bool:
    prefixes = ["20" if d.upper() in ("2A", "2B") else d for d in departments]   # 科西嘉的邮编是 20xxx
    return not prefixes or any((cp or "").startswith(x) for x in prefixes)


def parse_company(r: dict, departments=("75",)) -> dict:
    siege = r.get("siege") or {}
    site = None
    if _in_area(siege.get("code_postal"), departments):
        site = siege
    else:
        for m in r.get("matching_etablissements") or []:
            if _in_area(m.get("code_postal"), departments) and m.get("etat_administratif", "A") == "A":
                site = m
                break
    site = site or {}
    naf = r.get("activite_principale") or ""
    div = naf[:2]
    execs = []
    for d in r.get("dirigeants") or []:
        if d.get("type_dirigeant") == "personne morale" or _ROLE_SKIP.search(d.get("qualite") or ""):
            continue
        name = " ".join(x for x in (_title(d.get("prenoms", "").split(" ")[0] if d.get("prenoms") else ""),
                                    _title(d.get("nom"))) if x)
        if name:
            execs.append({"name": name, "role": d.get("qualite") or ""})
    code = r.get("tranche_effectif_salarie") or ""
    return {
        "siren": r.get("siren") or "",
        "name": r.get("nom_complet") or r.get("nom_raison_sociale") or "",
        "size_code": code,
        "size_label": SIZE_LABELS.get(code, code),
        "size_year": r.get("annee_tranche_effectif_salarie") or "",
        "category": r.get("categorie_entreprise") or "",
        "naf": naf,
        "division": div,
        "division_label": DIVISION_LABELS.get(div, f"NAF {div}"),
        "division_label_en": DIVISION_LABELS_EN.get(div, f"NAF {div}"),
        "hq_address": siege.get("adresse") or "",
        "hq_in_area": _in_area(siege.get("code_postal"), departments),
        "site_address": site.get("adresse") or "",
        "city": _title(site.get("libelle_commune") or ""),
        "arrondissement": _arrondissement(site.get("code_postal") or ""),
        "sites": r.get("nombre_etablissements_ouverts") or 0,
        "executives": execs[:4],
    }


def keep(c: dict, excluded_divisions=()) -> bool:
    return bool(c["siren"]) and c["division"] not in excluded_divisions and bool(c["site_address"])


def default_order(pool: list) -> list:
    """推荐顺序：总部在查询地区的在前；营业点少的（单一办公室）在前；同样时员工多的在前。"""
    rank = {code: -i for i, code in enumerate(SIZE_LABELS)}
    return sorted(pool, key=lambda c: (not c["hq_in_area"], min(c["sites"], 10), rank.get(c["size_code"], 9), c["name"]))


def pull(size_codes, include_groups: bool, departments=("75",), sections=(), excluded_divisions=(),
         progress=None, cancel=None, session=None) -> dict:
    """把满足基本条件的公司全部拉下来。返回 {total_api, pool, skipped, params}。"""
    s = session or requests.Session()
    params = build_params(size_codes, include_groups, departments, sections)
    pool, seen, skipped = [], set(), 0
    page, total_pages, total_api = 1, 1, 0
    last = 0.0
    while page <= total_pages:
        if cancel is not None and cancel.is_set():
            break
        wait = MIN_INTERVAL - (time.time() - last)
        if wait > 0:
            time.sleep(wait)
        last = time.time()
        d = _get(s, params | {"page": page})
        total_pages = int(d.get("total_pages") or 1)
        total_api = int(d.get("total_results") or 0)
        for r in d.get("results") or []:
            c = parse_company(r, departments)
            if c["siren"] in seen:
                continue
            seen.add(c["siren"])
            if keep(c, excluded_divisions):
                pool.append(c)
            else:
                skipped += 1
        if progress:
            progress(page, total_pages, len(pool))
        page += 1
    return {"total_api": total_api, "pool": default_order(pool), "skipped": skipped,
            "params": {k: v for k, v in params.items() if k != "per_page"}}


def _get(s, params: dict) -> dict:
    last = ""
    for attempt in range(4):
        try:
            resp = s.get(API, params=params, timeout=30)
        except requests.RequestException as e:
            last = f"Network error: {e}"
        else:
            if resp.status_code == 200:
                return resp.json()
            last = f"HTTP {resp.status_code}: {resp.text[:200]}"
            if resp.status_code not in (429, 500, 502, 503, 504):
                raise RegistryError(last)
        time.sleep(1.5 * (attempt + 1))
    raise RegistryError(last)


# ---------- 导入的公司名单（法国以外 / 手里已有名单） ----------

_IMPORT_COLS = {"name": ("company name", "company", "name", "nom", "entreprise", "societe"),
                "website": ("website", "site", "url", "domain"),
                "size": ("employees", "headcount", "size", "taille", "effectif"),
                "location": ("location", "address", "city", "ville", "adresse"),
                "industry": ("industry", "sector", "secteur", "activity"),
                "siren": ("siren",)}


def parse_import(rows: list) -> list:
    """rows：二维表，第一行是表头。没有 SIREN 的公司用名称 + 地点生成 id（imp-…），占 siren 的位置，后面流程不用变。"""
    rows = [[str(x if x is not None else "").strip() for x in r] for r in rows if any(str(x or "").strip() for x in r)]
    if len(rows) < 2:
        raise RegistryError("Need a header row and at least one company")
    head = [h.lower() for h in rows[0]]
    idx = {k: next((head.index(n) for n in names if n in head), None) for k, names in _IMPORT_COLS.items()}
    if idx["name"] is None:
        raise RegistryError("No company-name column (Company) in the header row")
    out, seen = [], set()
    for r in rows[1:]:
        get = lambda k: r[idx[k]] if idx[k] is not None and idx[k] < len(r) else ""  # noqa: E731
        name = get("name")
        if not name:
            continue
        digits = re.sub(r"\D", "", get("siren"))[:9]
        cid = digits if brands.is_siren(digits) else "imp-" + hashlib.sha1(f"{name}|{get('location')}".lower().encode()).hexdigest()[:10]
        if cid in seen:
            continue
        seen.add(cid)
        size, industry = get("size"), get("industry")
        out.append({"siren": cid, "name": name, "size_code": size or "?", "size_label": size, "size_year": "", "category": "",
                    "naf": "", "division": industry or "?", "division_label": industry or "Not given",
                    "division_label_en": industry, "hq_address": get("location"), "hq_in_area": True,
                    "site_address": get("location"), "city": get("location"), "arrondissement": "", "sites": 1, "executives": [],
                    "website": get("website"), "imported": True})
    if not out:
        raise RegistryError("No usable rows")
    return out
