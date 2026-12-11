"""导出：Excel（目标公司 + 外联模板 + 每家填好的邮件）和英文 Markdown。

没凑满目标数时，两份导出的开头都会写明缺几家。
"""
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from app import brands, registry, research
from app import templates as tpl
from app.llm import usage_cost

ACCOUNT_COLUMNS = ["#", "Company", "Website", "Size (employees)", "Location", "Sector",
                   "Contact person", "Contact title", "Found via", "Contact source", "Checked on LinkedIn", "SIREN"]


FOUND_VIA = {"linkedin": "LinkedIn", "web": "Web search", "web+linkedin": "Web search, confirmed on LinkedIn",
             "manual": "Added manually"}


def final_accounts(c: dict) -> list:
    """完成的公司，按池子里的顺序。"""
    order = {x["siren"]: i for i, x in enumerate(c.get("pool") or [])}
    accs = [a for a in (c.get("accounts") or {}).values() if a.get("status") == "complete" and not a.get("removed")]
    return sorted(accs, key=lambda a: order.get(a["siren"], 10 ** 6))


def _company(c: dict, siren: str) -> dict:
    return next((x for x in c.get("pool") or [] if x["siren"] == siren), {})


def account_rows(c: dict) -> list:
    rows = []
    for i, a in enumerate(final_accounts(c), 1):
        co, ct = _company(c, a["siren"]), research.primary(a)
        rows.append({
            "#": i, "Company": tpl.account_vars(a, ct)["company"] or a.get("display_name") or co.get("name", ""), "Website": a.get("website", ""),
            "Size (employees)": co.get("size_label", "") + (f" (INSEE {co.get('size_year')})" if co.get("size_year") else ""),
            "Location": co.get("site_address", "").title(),
            "Sector": co.get("division_label_en") or co.get("naf", ""),
            "Contact person": ct.get("name", ""), "Contact title": ct.get("title", ""),
            "Found via": FOUND_VIA.get(a.get("source") or ("web+linkedin" if ct.get("check") == "linkedin" else "web"), ""),
            "Contact source": (ct.get("linkedin") or {}).get("url") or ct.get("source_url", ""),
            "Checked on LinkedIn": linkedin_label(ct),
            "SIREN": a["siren"] if brands.is_siren(a["siren"]) else "",
        })
    return rows


def linkedin_label(ct: dict) -> str:
    li = ct.get("linkedin") or {}
    if li.get("status") == "current":
        return f"yes — currently at the company ({li.get('checked_at', '')})" + (
            f"; replaces {ct['replaces']}" if ct.get("replaces") else "")
    return "yes — confirmed manually" if ct.get("confirmed") else "not yet"


def _shortfall(c: dict, target: int) -> str:
    n = len(final_accounts(c))
    return "" if n >= target else f"Only {n} of the required {target} accounts are complete ({target - n} missing)."


def _stamp() -> str:
    return f"{datetime.now():%Y%m%d_%H%M}"


def export_xlsx(c: dict, s: dict, out_dir: Path = None, tdata: dict = None) -> Path:
    out_dir = out_dir or brands.exports_dir()
    wb = Workbook()
    ws = wb.active
    ws.title = "Target accounts"
    short = _shortfall(c, s["target"])
    if short:
        ws.append([short])
        ws["A1"].font = Font(bold=True, color="B23A3A")
    ws.append(ACCOUNT_COLUMNS)
    head_row = ws.max_row
    for r in account_rows(c):
        ws.append([r[k] for k in ACCOUNT_COLUMNS])

    tdata = tdata if tdata is not None else tpl.load()
    ws2 = wb.create_sheet("Outreach templates")
    ws2.append(["Persona", "LinkedIn keywords", "Channel", "Touch", "Date", "Subject", "Message"])
    for p, kw in _personas(tdata):
        for channel, label, touch, subject, message in template_rows(p):
            ws2.append([p["name"], kw, channel, label, _date(p, touch), subject, message])

    ws3 = wb.create_sheet("Personalized outreach")
    ws3.append(PERSONAL_COLUMNS)
    for i, r in enumerate(personal_rows(c, s, tdata), 1):
        ws3.append([i] + [r[k] for k in PERSONAL_COLUMNS[1:]])

    for sheet, hr in ((ws, head_row), (ws2, 1), (ws3, 1)):
        for cell in sheet[hr]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="3E5C46")
        for col in sheet.columns:
            width = min(70, max(8, max(len(str(x.value or "").split("\n")[0]) for x in col[hr - 1:]) + 2))
            sheet.column_dimensions[col[0].column_letter].width = width
            for x in col[hr:]:
                x.alignment = Alignment(wrap_text=True, vertical="top")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{brands.slug(brands.load()['name'])}_prospecting_{c['id']}_{_stamp()}.xlsx"
    if brands.load().get("is_demo"):
        from app import public_demo as demo
        demo.mark_workbook(wb)
    wb.save(path)
    return path


def build_report(c: dict, s: dict, prices: dict, tdata: dict = None) -> str:
    tdata = tdata if tdata is not None else tpl.load()
    rows = account_rows(c)
    pull = c.get("pull") or {}
    u = c.get("usage") or {}
    cost = usage_cost(u.get("by_model") or {}, u.get("searches", 0), prices)["usd"]
    tried = len(c.get("accounts") or {})
    L = [f"# {brands.load()['name']} — Prospecting report\n"]
    if brands.load().get("is_demo"):
        from app import public_demo as demo
        L += ["> " + demo.NOTICE, ""]
    short = _shortfall(c, s["target"])
    if short:
        L.append(f"> **{short}**\n")
    area = registry.area_label(s.get("departments"))
    sizes = ", ".join(fill_label(x) for x in s["size_codes"])
    sectors = ", ".join(registry.SECTIONS.get(x, x) for x in s.get("sections") or []) or "all sectors"
    L.append(f"**Segment:** companies with {sizes} employees in {area} ({sectors}).\n")
    L.append("## How the accounts were found\n")
    imported = pull.get("imported", 0)
    kept = pull.get("kept", len(c.get("pool") or []))
    if pull.get("params"):
        L.append(f"1. **Large base first.** Pulled every active company from the official French company register "
                 f"(INSEE Sirene via annuaire-entreprises.data.gouv.fr) with an office in {area}, "
                 f"{sizes} employees, {sectors}; associations"
                 + (" and excluded NAF divisions " + ", ".join(s["excluded_divisions"]) if s.get("excluded_divisions") else "")
                 + " removed"
                 + (", independent SMEs only (no group subsidiaries)" if not s.get("include_groups") else "")
                 + (f", plus {imported} from an imported list" if imported else "")
                 + f": **{kept} companies**. Headcount and address of registered companies come from the register, not from AI.")
    else:
        L.append(f"1. **Company list.** Imported **{kept} companies** from a list; size and address are as given in the list.")
    if brands.load().get("public_snapshot"):
        L.append("2. **Public-source contact research.** Business roles were searched on actual public pages and source URLs are retained. No logged-in LinkedIn check was performed; current employment and purchasing authority still need confirmation.")
    else:
        L.append(f"2. **Find the right person on LinkedIn.** Went down the list and, for each company, searched LinkedIn "
                 f"for each persona's job titles in priority order ({' → '.join(r['label'] for r in tpl.search_roles(tdata))}); "
                 f"a contact counts only if "
                 f"LinkedIn shows them *currently* in that role at that company (the evidence line is kept). Companies with no "
                 f"match on LinkedIn could be enriched with AI web search (the source page must be among the pages the search "
                 f"actually returned), then re-checked on LinkedIn.")
    L.append(f"3. **Stop at {s['target']}.** {tried} companies researched to reach {len(rows)} accounts with a named contact; "
             f"≈ ${cost:.2f} of AI usage.\n")
    L.append(f"## Target accounts ({len(rows)}/{s['target']})\n")
    L.append("| # | Company | Size | Location | Contact person |")
    L.append("|---|---|---|---|---|")
    for r in rows:
        site = f"[{r['Company']}]({r['Website']})" if r["Website"] else r["Company"]
        who = f"{r['Contact person']} — {r['Contact title']}"
        if r["Contact source"]:
            who += f" ([source]({r['Contact source']}))"
        L.append(f"| {r['#']} | {site} | {r['Size (employees)']} | {r['Location']} | {who} |")
    L.append("\n## Outreach sequence\n")
    L.append("One sequence per persona: two emails, plus two LinkedIn options (an InMail, or a connection request "
             "followed by a message once accepted). Each account gets the sequence of the persona its contact was "
             "found under. Placeholders in [brackets] are filled per account (company name and job title as written "
             "on LinkedIn).\n")
    for p, kw in _personas(tdata):
        L.append(f"### {p['name']}\n")
        if kw:
            L.append(f"*LinkedIn keywords: {kw}*\n")
        for group, touches in tpl.GROUPS.items():
            L.append(f"#### {group}\n")
            for touch in touches:
                t = tpl.active(p, touch)
                day = _date(p, touch)
                L.append(f"**{tpl.TOUCH_LABELS[touch]}**" + (f" ({day})" if day else ""))
                if not t:
                    L.append("\n*(no template yet)*\n")
                elif touch == "connect":
                    L.append("\n*Connection request note:*\n\n> " + (t.get("note") or "(no note)").replace("\n", "\n> ")
                             + "\n\n*Message after acceptance:*\n\n" + (t.get("body") or "(not written yet)") + "\n")
                else:
                    L.append(f"  \n*Subject: {t.get('subject', '')}*\n\n{t['body']}\n")
    prs = personal_rows(c, s, tdata)
    if prs:
        L.append("### Which sequence each account gets\n")
        L.append("| # | Company (as on LinkedIn) | Contact | Persona |")
        L.append("|---|---|---|---|")
        for i, r in enumerate(prs, 1):
            L.append(f"| {i} | {r['Company (as on LinkedIn)']} | {r['Contact']} — {r['Job title']} | "
                     f"{r['Persona'] or 'not assigned yet'} |")
    return "\n".join(L)


PERSONAL_COLUMNS = ["#", "Company (as on LinkedIn)", "Contact", "Job title", "Persona",
                    "Email 1 — date", "Email 1 — subject", "Email 1 — body",
                    "Follow-up — date", "Follow-up — subject", "Follow-up — body",
                    "InMail — date", "InMail — subject", "InMail — body",
                    "Connection request — date", "Connection request — note", "After acceptance — message",
                    "Notes"]


def template_rows(p: dict) -> list:
    """一个 persona 的模板，一行一条消息：(channel, 名称, touch, subject, message)；connect 拆成两行。"""
    out = []
    for channel, touches in tpl.GROUPS.items():
        for touch in touches:
            t = tpl.active(p, touch)
            if touch == "connect":
                out.append((channel, "Connection request", touch, "", (t or {}).get("note", "") if t else "(no template yet)"))
                out.append((channel, "After acceptance", touch, "", (t or {}).get("body", "") if t else "(no template yet)"))
            else:
                out.append((channel, tpl.TOUCH_LABELS[touch], touch, (t or {}).get("subject", ""),
                            t["body"] if t else "(no template yet)"))
    return out


def _date(p: dict, touch: str) -> str:
    """persona 每一步可选的发送日期（③ 里从日历选，存 persona.dates）；没设就空。"""
    return ((p or {}).get("dates") or {}).get(touch) or ""


def _personas(tdata: dict) -> list:
    return [(p, ", ".join(p.get("titles") or [])) for p in tdata.get("personas") or []]


def personal_rows(c: dict, s: dict, tdata: dict) -> list:
    """每家公司填好的邮件和 LinkedIn 消息（templates.personalize），没归类 / 缺模板 / 变量没填写在 Notes 列。"""
    out = []
    for r in tpl.personalize(final_accounts(c), tdata, research.primary):
        t = r["touches"]
        missing = ["not assigned to a persona"] if r["status"] == "unassigned" else []
        missing += [f"no {tpl.TOUCH_LABELS[k]} template" for k in r["no_template"]]
        if r["missing"]:
            missing.append("unfilled: " + ", ".join(r["missing"]))
        out.append({"Company (as on LinkedIn)": r["vals"]["company"], "Contact": r["contact"],
                    "Job title": r["vals"]["title"], "Persona": r["persona"],
                    "Email 1 — date": r["dates"].get("email1", ""),
                    "Follow-up — date": r["dates"].get("followup", ""),
                    "InMail — date": r["dates"].get("inmail", ""),
                    "Connection request — date": r["dates"].get("connect", ""),
                    "InMail — subject": (t.get("inmail") or {}).get("subject", ""),
                    "InMail — body": (t.get("inmail") or {}).get("body", ""),
                    "Connection request — note": (t.get("connect") or {}).get("note", ""),
                    "After acceptance — message": (t.get("connect") or {}).get("body", ""),
                    "Email 1 — subject": (t.get("email1") or {}).get("subject", ""),
                    "Email 1 — body": (t.get("email1") or {}).get("body", ""),
                    "Follow-up — subject": (t.get("followup") or {}).get("subject", ""),
                    "Follow-up — body": (t.get("followup") or {}).get("body", ""),
                    "Notes": "; ".join(missing)})
    return out


def fill_label(code: str) -> str:
    return registry.SIZE_LABELS.get(code, code)


def export_md(c: dict, s: dict, prices: dict, out_dir: Path = None, tdata: dict = None) -> Path:
    out_dir = out_dir or brands.exports_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{brands.slug(brands.load()['name'])}_prospecting_{c['id']}_{_stamp()}.md"
    path.write_text(build_report(c, s, prices, tdata), encoding="utf-8")
    return path

