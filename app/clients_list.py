"""已有客户名单（排除用）：品牌目录的 existing_clients.json。

可以导入 Excel / CSV / 文本 / 粘贴，选「追加」或「替换」。公司池里匹配上的公司不进 ② 查联系人。

匹配：名单里有 SIREN 就按 SIREN；否则按名称规范化后相等或前缀（「Greenly」排除「GREENLY」「Greenly SAS」，
不排除「GREENLYTICS」）。登记名和品牌名不同的（fifty-five 登记为「55 SAS」）只能靠 SIREN，导入时尽量带 SIREN 列。
"""
import csv
import io
import json
import re
from datetime import datetime
from pathlib import Path

from app import brands
from app.research import norm_name

NAME_HEADERS = ("company", "client", "name", "nom", "société", "societe", "entreprise", "raison sociale",
                "account", "公司", "客户", "名称")  # i18n-ok：认中文表头
SIREN_HEADERS = ("siren", "siret")


class ClientsError(Exception):
    pass


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _path() -> Path:
    return brands.path("existing_clients.json")


def load(path: Path = None) -> dict:
    path = path or _path()
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("items"), list):
            return d
    except (OSError, json.JSONDecodeError):
        pass
    return {"updated_at": _now(), "items": []}


def save(d: dict, path: Path = None) -> None:
    path = path or _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


# ---------- 解析导入的文件 / 文字 ----------

def _siren(value) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    return digits[:9] if len(digits) in (9, 14) else ""


def _from_rows(rows: list) -> list:
    """rows：二维表。第一行像表头（有公司名 / SIREN 列）就按表头取，否则每行取第一个非空格子当名称。"""
    rows = [[("" if c is None else str(c)).strip() for c in r] for r in rows if any(str(c or "").strip() for c in r)]
    if not rows:
        return []
    head = [h.lower() for h in rows[0]]
    name_col = next((i for i, h in enumerate(head) if any(k in h for k in NAME_HEADERS)), None)
    siren_col = next((i for i, h in enumerate(head) if any(k in h for k in SIREN_HEADERS)), None)
    body = rows[1:] if (name_col is not None or siren_col is not None) else rows
    out = []
    for r in body:
        name = r[name_col] if name_col is not None and name_col < len(r) else next((c for c in r if c), "")
        siren = _siren(r[siren_col]) if siren_col is not None and siren_col < len(r) else ""
        if not siren:  # 没有 SIREN 列时，名称格子里自带的 9 位数也认
            m = re.search(r"\b\d{3}\s?\d{3}\s?\d{3}\b", name)
            if m and name_col is None:
                siren = _siren(m.group(0))
                name = (name[:m.start()] + name[m.end():]).strip(" ,;-\t")
        if name or siren:
            out.append({"name": name, "siren": siren})
    return out


def parse_text(text: str) -> list:
    lines = [l for l in (text or "").splitlines() if l.strip()]
    if not lines:
        return []
    sample = "\n".join(lines[:5])
    if any(d in sample for d in ("\t", ";", ",")):
        delim = max(("\t", ";", ","), key=sample.count)
        return _from_rows(list(csv.reader(io.StringIO("\n".join(lines)), delimiter=delim)))
    return _from_rows([[l] for l in lines])


def parse_file(path) -> list:
    path = Path(path)
    ext = path.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        try:
            ws = load_workbook(path, read_only=True, data_only=True).worksheets[0]
        except Exception as e:  # noqa: BLE001
            raise ClientsError(f"Cannot read this Excel file: {e}")
        return _from_rows([list(r) for r in ws.iter_rows(values_only=True)])
    if ext in (".csv", ".txt", ".tsv", ""):
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "cp1252", "gbk"):
            try:
                return parse_text(raw.decode(enc))
            except UnicodeDecodeError:
                continue
        raise ClientsError("Unrecognised file encoding; save it as UTF-8 and try again")
    raise ClientsError(f"Unsupported  {ext}  file (supported: .xlsx / .csv / .txt)")


def merge(d: dict, items: list, mode: str, source: str) -> dict:
    """mode = append（追加，按 SIREN / 名称去重）或 replace（整个名单换成这次导入的）。"""
    new = [{"name": i["name"], "siren": i.get("siren", ""), "source": source} for i in items if i.get("name") or i.get("siren")]
    old = [] if mode == "replace" else list(d.get("items") or [])
    seen_s = {i["siren"] for i in old if i.get("siren")}
    seen_n = {norm_name(i["name"]) for i in old if i.get("name")}
    for i in new:
        if (i["siren"] and i["siren"] in seen_s) or (not i["siren"] and norm_name(i["name"]) in seen_n):
            continue
        old.append(i)
        seen_s.add(i["siren"])
        seen_n.add(norm_name(i["name"]))
    return {"updated_at": _now(), "items": old}


# ---------- 匹配 ----------

def keys(d: dict) -> tuple:
    sirens = {i["siren"] for i in d.get("items") or [] if i.get("siren")}
    names = [norm_name(i["name"]) for i in d.get("items") or [] if i.get("name")]
    return sirens, [n for n in names if n]


def is_excluded(company: dict, ks: tuple) -> bool:
    sirens, names = ks
    if company.get("siren") in sirens:
        return True
    n = norm_name(company.get("name", ""))
    return any(n == k or n.startswith(k + " ") for k in names)


def excluded_sirens(pool: list, d: dict, accounts: dict = None) -> list:
    """登记名 / SIREN 对上名单的，加上查联系人时发现品牌名是已有客户的（account status = client）。"""
    ks = keys(d)
    out = [c["siren"] for c in pool if is_excluded(c, ks)]
    seen = set(out)
    for s, a in (accounts or {}).items():
        if a.get("status") == "client" and s not in seen:
            out.append(s)
    return out


_AT = re.compile(r"\bat\s+(.+)$", re.IGNORECASE)


def brand_names(acc: dict) -> list:
    """查完联系人后知道的公司品牌名：网页搜索给的 display_name、LinkedIn 上「Current: … at <公司>」里的公司名。"""
    names = [acc.get("display_name") or ""]
    for ct in acc.get("contacts") or []:
        li = ct.get("linkedin") or {}
        if li.get("status") != "current":  # 离职的人「现在在别家」，那个公司名不是这家公司的品牌
            continue
        names.append(li.get("current_company") or "")
        m = _AT.search(li.get("evidence") or "")
        if m:
            names.append(m.group(1))
    return [n.strip() for n in names if n and n.strip()]


def brand_match(acc: dict, d: dict) -> str:
    """品牌名对上已有客户名单就返回那个客户名（「Greenly」的法人叫 OFFSPEND，登记名对不上，只能这时候发现）。"""
    _sirens, names = keys(d)
    for b in brand_names(acc):
        n = norm_name(b)
        for item in d.get("items") or []:
            k = norm_name(item.get("name", ""))
            if k and (n == k or n.startswith(k + " ")):
                return item["name"]
    return ""


def mark_if_client(acc: dict, d: dict) -> dict:
    hit = brand_match(acc, d)
    if hit:
        acc["status"] = "client"
        acc["client_match"] = hit
    return acc
