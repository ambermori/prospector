"""④ 导出：线索分档报告（English .md）+ 分档表（.xlsx）。

报告里的 prompt 和输出都是从品牌目录的 raw/ 原样读出来的（lead_ai.read_call），不是改写过的。
"""
import json
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from app import brands, lead_ai, leads

ABBR = {"Strong": "Strong", "Moderate": "Moderate", "Weak": "Weak", "Unknown": "Unknown"}


def export(data: dict, out_dir: Path = None) -> Path:
    out_dir = out_dir or brands.exports_dir()
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    base = brands.slug(data["brand"]["name"])
    md = out_dir / f"{base}_prioritisation_{stamp}.md"
    md.write_text(build_report(data), encoding="utf-8")
    export_xlsx(data, out_dir / f"{base}_prioritisation_{stamp}.xlsx")
    return md


# ---------- 公共小函数 ----------

def size_text(x: dict) -> str:
    if x.get("size_label"):
        return f"{x['size_label']} employees"
    return f"{x.get('size_value') or '?'} {x.get('size_unit') or ''}".strip()


def match_text(e: dict) -> str:
    if not e:
        return "not enriched yet"
    m = {"exact": "identity verified", "possible": "possible match only (not used)",
         "none": "no verifiable match online"}[e.get("match", "none")]
    ev = e.get("evidence") or {}
    return m + (f": {ev['value']}" if ev.get("value") else "")


def verified_facts(e: dict) -> list:
    if e.get("match") != "exact":
        return []
    out = []
    for key, label in (("website", "Website"), ("linkedin", "LinkedIn"), ("size", "Size stated online"),
                       ("positioning", "Positioning"), ("current_setup", "Current setup")):
        f = e.get(key) or {}
        if f.get("value") and f.get("check") == "verified":
            v = f"{f['value']} {f.get('unit') or ''}".strip() if key == "size" else f["value"]
            out.append((f"{label}: {v}", f["source_url"]))
    for ev in e.get("events") or []:
        if ev.get("check") == "verified":
            out.append((f"Event ({ev.get('date') or 'n.d.'}): {ev['value']}", ev["source_url"]))
    return out


def contact_text(x: dict) -> str:
    c = leads.contact_of(x)
    if c:
        return f"{c['name']} - {c['title']} ({c['url']})" + (f", {c['email']}" if c.get("email") else "")
    return ""


def _md(s) -> str:
    return str(s or "").replace("|", "\\|").replace("\n", " ")


def _signals(dim: dict, facts: dict, side: str) -> list:
    """亮点 / 缺点 → ['signal [F2: source] (inference)', …]"""
    out = []
    for s in dim.get(side) or []:
        refs = ", ".join(f"{f}" for f in s["fact_ids"])
        out.append(f"{s['signal']}" + (f" [{refs}]" if refs else "") + (" (inference)" if s["kind"] == "inference" else ""))
    return out


# ---------- xlsx ----------

COLUMNS = ["#", "Tier", "Start with", "Company", "Segment", "Size", "Location", "Current vendor (list)", "Notes (list)",
           *[leads.DIM_EN[k] for k in leads.DIMENSIONS], "Data confidence", "Outreach status", "Rationale",
           "Strongest positive", "Main risk / gap", "Next action", "Borderline note",
           *[f"{leads.DIM_EN[k]} - positives / negatives / gaps" for k in leads.DIMENSIONS],
           "Facts used (id, kind, source)", "Identity check", "Rejected namesakes", "Contact"]


def lead_row(i: int, x: dict) -> dict:
    a = x.get("assess") or {}
    row = {"#": i, "Tier": a.get("tier", ""), "Start with": "yes" if x.get("start") else "", "Company": x["name"],
           "Segment": x["segment"], "Size": size_text(x), "Location": x["location"],
           "Current vendor (list)": "" if x.get("siren") else x.get("vendor", ""), "Notes (list)": x.get("notes", ""),
           "Data confidence": f"{a.get('confidence', '')}: {a.get('confidence_reason', '')}" if a else "",
           "Outreach status": leads.STATUS_EN[x["status"]]}
    for k in ("rationale", "strongest_positive", "main_risk_or_gap", "next_action", "borderline_note"):
        row[{"rationale": "Rationale", "strongest_positive": "Strongest positive", "main_risk_or_gap": "Main risk / gap",
             "next_action": "Next action", "borderline_note": "Borderline note"}[k]] = a.get(k, "")
    for k in leads.DIMENSIONS:
        d = a.get(k) or {}
        row[leads.DIM_EN[k]] = d.get("assessment", "")
        parts = [f"+ {s}" for s in _signals(d, {}, "positives")] + [f"- {s}" for s in _signals(d, {}, "negatives")] + \
                [f"? {g}" for g in d.get("gaps") or []]
        row[f"{leads.DIM_EN[k]} - positives / negatives / gaps"] = "\n".join(parts)
    row["Facts used (id, kind, source)"] = "\n".join(f"{f['id']} ({f['kind']}): {f['fact']} - {f['source']}" for f in a.get("facts") or [])
    e = x.get("enrich") or {}
    row["Identity check"] = match_text(e)
    row["Rejected namesakes"] = "\n".join(f"{r['name']} ({r['location']}): {r['reason']} - {r['url']}" for r in e.get("rejected") or [])
    row["Contact"] = contact_text(x)
    return row


def export_xlsx(data: dict, path: Path) -> Path:
    wb = Workbook()
    for n, (which, title) in enumerate((("mock", "Lead list"), ("real", "Company pool accounts"))):
        ws = wb.active if n == 0 else wb.create_sheet()
        ws.title = title
        ws.append(COLUMNS)
        for i, x in enumerate(data[which], 1):
            r = lead_row(i, x)
            ws.append([r[c] for c in COLUMNS])
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="3E5C46")
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "E2"
    if data["brand"].get("is_demo"):
        from app import demo
        demo.mark_workbook(wb)
    wb.save(path)
    return path


# ---------- md 报告 ----------

def build_report(data: dict) -> str:
    if data["brand"].get("is_demo"):
        return build_demo_report(data)
    mock, real = data["mock"], data["real"]
    L = [f"# {data['brand']['name']} - AI enrichment and lead prioritisation", "",
         f"_{datetime.now():%d %b %Y}. Every fact carries its source. Facts from the lead list are marked as list data "
         "(not independently verified); web facts count only if the AI actually opened the cited page._", ""]

    L += ["## Summary", ""]
    start = data["start_with"].get("mock") or []
    names = {x["id"]: x["name"] for x in mock}
    if start:
        L.append("**Start with:**")
        L += [f"{i}. **{_md(names.get(s['id'], s['id']))}** - {_md(s['reason'])}" for i, s in enumerate(start, 1)]
        L.append("")
    tiers = {t: [x["name"] for x in mock if leads.tier(x) == t] for t in "ABC"}
    L.append(f"- **A - high priority:** {', '.join(tiers['A']) or 'none'}.")
    L.append(f"- **B - medium priority:** {', '.join(tiers['B']) or 'none'}.")
    L.append(f"- **C - low priority:** {', '.join(tiers['C']) or 'none'}.")
    enriched = [x for x in mock if x.get("enrich")]
    exact = [x for x in enriched if x["enrich"]["match"] == "exact"]
    if enriched:
        L.append(f"- **Web enrichment:** {len(exact)} of {len(enriched)} leads matched a real organisation at the stated "
                 "location; the others are marked *Needs account research* and their assessments rest on the list's own data."
                 + (f" The same pipeline ran on {len(real)} companies from the company pool." if real else ""))
    L.append("")

    L += ["## Approach", "",
          "1. **Enrich** (GPT-6 with web search, one call per lead). The first step is an identity check: the organisation "
          "must exist under that name (or SIREN) at that location, otherwise similar businesses are listed as rejected and "
          "nothing is copied from them. Then: website, LinkedIn page, size, positioning, recent dated events and current "
          f"{data['brand']['setup_label']}, each with the page it came from. A fact counts only if its URL is one of the pages the model "
          "actually opened in that call.",
          "2. **Assess** (GPT-6, one call for the whole list). Four dimensions, each with positives, negatives, information "
          "gaps and a qualitative judgement (Strong / Moderate / Weak / Unknown). Every signal cites the fact ids it rests "
          "on and says whether it is a stated fact or an inference.",
          "3. **Prioritise** (GPT-6, one call for the whole list). The assessments go back in with fixed A / B / C "
          "definitions; the model tiers every lead, explains borderline calls, gives the next action and picks the leads "
          "to start with.",
          "4. **Outreach status** (rules in code, outside the tiering): *Outreach-ready* when a verified named "
          "decision-maker exists, *Needs contact enrichment* when the account is verified but has no contact yet, "
          "*Needs account research* when the identity could not be verified.",
          "5. **Contact enrichment** (GPT-6 with web search) only for tier A accounts whose identity is verified; emails "
          "only if published on a page, never guessed.", "",
          "**Design choices**", "",
          "- **No numeric scores, weights or cut-offs.** Without a conversion history, a score of 80 is not "
          "meaningfully better than 85; fixed definitions and written evidence are more honest and easier to challenge.",
          "- **Unknown is not negative.** An unknown vendor or no known event is an information gap, never a reason on its "
          "own to rank a lead lower.",
          "- **Reach is not value.** Whether a contact can be found decides the next action, not how attractive the account is.",
          "- **One fact, one advantage.** The same fact may not count as a strength in two dimensions unless it supports a "
          "genuinely different conclusion.",
          "- **Tiers are sales-resource priority, not predicted conversion.** They should be recalibrated once reply and "
          "meeting rates are known.", ""]

    L += ["## Criteria (as given to the AI)", "", "**Dimensions**", "", "```text", data["rules"]["dims"], "```", "",
          "**Tiers**", "", "```text", data["rules"]["tiers"], "```", "", f"**{data['brand']['name']} facts the AI may cite**", ""]
    L += [f"- [{f['id']}] {f['text']}" + (f" ([source]({f['url']}))" if f["url"].startswith("http") else f" ({f['url']})" if f["url"] else "")
          for f in data["rules"]["facts"]]
    L.append("")

    for which, title in (("mock", "Results - lead list"), ("real", "Results - companies from the company pool")):
        rows = data[which]
        if not rows:
            continue
        L += [f"## {title}", "",
              "| # | Tier | Company | Size | Potential | Switching | Timing | ICP fit | Confidence | Status | Rationale | Next action |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for i, x in enumerate(rows, 1):
            a = x.get("assess") or {}
            t = (a.get("tier") or "-") + (" ★" if x.get("start") else "")
            L.append(f"| {i} | {t} | {_md(x['name'])} ({_md(x['segment'])}) | {_md(size_text(x))} | "
                     + " | ".join((a.get(k) or {}).get("assessment", "-") for k in leads.DIMENSIONS)
                     + f" | {a.get('confidence', '-')} | {leads.STATUS_EN[x['status']]} | {_md(a.get('rationale'))} | "
                       f"{_md(a.get('next_action'))} |")
        L += ["", "★ = in the start-with list.", ""]
        if which == "real":
            for x in rows:
                facts = verified_facts(x.get("enrich") or {})
                if facts:
                    L.append(f"- **{x['name']}**: " + "; ".join(f"[{_md(t)}]({u})" for t, u in facts))
            L.append("")

    L += ["## Lead-by-lead assessment (lead list)", ""]
    for x in data["mock"]:
        a = x.get("assess")
        if not a:
            continue
        L += [f"### {x['name']} - tier {a['tier']}", "",
              f"{_md(x['segment'])}, {_md(size_text(x))}, {_md(x['location'])}; vendor: {_md(x.get('vendor'))}; "
              f"notes: {_md(x.get('notes'))}. Data confidence: **{a['confidence']}** - {a['confidence_reason']}", "",
              f"- **Why this tier:** {a['rationale']}",
              f"- **Strongest positive:** {a['strongest_positive']}",
              f"- **Main risk / gap:** {a['main_risk_or_gap']}",
              f"- **Next action:** {a['next_action']}"]
        if a.get("borderline_note"):
            L.append(f"- **Borderline:** {a['borderline_note']}")
        for fl in a.get("time_flags") or []:
            L.append(f"- **Date check flag (code):** {_md(fl)}")
        L += ["", "| Dimension | Judgement | Positives | Negatives | Gaps |", "| --- | --- | --- | --- | --- |"]
        for k in leads.DIMENSIONS:
            d = a.get(k) or {}
            L.append(f"| {leads.DIM_EN[k]} | {d.get('assessment', '')} | {_md('; '.join(_signals(d, {}, 'positives')) or '-')} | "
                     f"{_md('; '.join(_signals(d, {}, 'negatives')) or '-')} | {_md('; '.join(d.get('gaps') or []) or '-')} |")
        L += ["", "Facts: " + "; ".join(f"{f['id']} ({f['kind']}) {_md(f['fact'])}" for f in a.get("facts") or []), ""]

    rej = [(x, r) for x in mock for r in (x.get("enrich") or {}).get("rejected") or []]
    if rej:
        L += ["## Namesakes the AI found and rejected", "",
              "These real organisations came up in the searches but are not the lead (different name or location). "
              "Copying their data would have produced confident, wrong enrichment.", "",
              "| Lead | Rejected candidate | Reason |", "| --- | --- | --- |"]
        for x, r in rej:
            cand = f"[{_md(r['name'])}]({r['url']})" if r.get("url") else _md(r["name"])
            L.append(f"| {_md(x['name'])} | {cand} | {_md(r['reason'])} |")
        L.append("")

    L += lessons_section(data["brand"].get("report_notes") or [])
    L += prompts_section(data)
    L += automation_section()
    return "\n".join(L) + "\n"


def build_demo_report(data):
    from app import demo
    lines = [f"# {data['brand']['name']} - Demo priority report", "", "> " + demo.NOTICE, "",
             "Identity matches, contact readiness, evidence and ratings below are simulated. No websites or LinkedIn profiles were checked.", ""]
    for which, title in (("mock", "Independent lead list"), ("real", "Company pool contacts")):
        lines += ["## " + title, "", "| Company | Tier | Readiness (simulated) | Next action |", "| --- | --- | --- | --- |"]
        for row in data[which]:
            a = row.get("assess") or {}
            lines.append(f"| {_md(row['name'])} | {a.get('tier', '-')} | {leads.STATUS_EN[row['status']]} | {_md(a.get('next_action', 'Review scenario'))} |")
        for row in data[which]:
            a = row.get("assess") or {}
            lines += ["", "### " + row["name"], a.get("rationale", "Not assessed in the demo yet."), "",
                      "- Main gap: " + a.get("main_risk_or_gap", "Review scenario"),
                      "- Fictional contact: " + (contact_text(row) or "Not added yet")]
            for dim in leads.DIMENSIONS:
                lines.append(f"- {leads.DIM_EN[dim]}: {(a.get(dim) or {}).get('assessment', 'Unknown')}")
            lines += ["", "Scenario facts: " + "; ".join(f["fact"] for f in a.get("facts") or []), ""]
        for call in data["assess_calls"].get(which, []):
            lines += _show(call, f"Offline scenario replay - {title}")
    return "\n".join(lines) + "\n"


def _call_of(x: dict, kind: str):
    return next((c for c in reversed(x.get("calls") or []) if c["kind"] == kind), None)


def _show(c: dict, title: str) -> list:
    rc = lead_ai.read_call(c["raw"]) if c else None
    if not rc:
        return []
    out = [f"#### {title}", "",
           f"Model `{rc['model']}`" + (", web search tool on" if rc["tools"] else ", no web search")
           + f"; {c.get('seconds', 0):.0f} s; ${c.get('usd', 0):.3f}.", "", "**Prompt (verbatim):**", "", "```text", rc["prompt"], "```", ""]
    if rc["queries"]:
        out += ["**Searches the model ran:** " + "; ".join(f"`{q}`" for q in rc["queries"][:15]), ""]
    try:
        pretty = json.dumps(json.loads(rc["output"]), ensure_ascii=False, indent=1)
    except ValueError:
        pretty = rc["output"]
    out += ["**Output (verbatim JSON):**", "", "```json", pretty, "```", ""]
    return out


def prompts_section(data: dict) -> list:
    L = ["## Prompts and outputs", "",
         "The exact prompts sent and the raw outputs returned (OpenAI GPT-6 through the Responses API: with the "
         "web_search tool for enrichment, without tools for assessment and prioritisation). Every call is also stored as "
         "a JSON file with the full request and response.", ""]
    mock, real = data["mock"], data["real"]
    picks = []
    rejected = next((x for x in mock if (x.get("enrich") or {}).get("rejected")), None)
    if rejected:
        picks.append((rejected, "enrich", f"Account enrichment - {rejected['name']} (lead list, namesake rejected)"))
    other = next((x for x in mock if (x.get("enrich") or {}).get("match") == "none" and x is not rejected), None)
    if other:
        why = "namesake rejected" if other["enrich"].get("rejected") else "no match"
        picks.append((other, "enrich", f"Account enrichment - {other['name']} (lead list, {why})"))
    hit = next((x for x in real if (x.get("enrich") or {}).get("match") == "exact"), None)
    if hit:
        picks.append((hit, "enrich", f"Account enrichment - {hit['name']} (company pool)"))
    con = next((x for x in mock + real if _call_of(x, "contacts")), None)
    if con:
        picks.append((con, "contacts", f"Contact enrichment - {con['name']}"))
    for x, kind, title in picks:
        L += _show(_call_of(x, kind), title)
    calls = data["assess_calls"].get("mock") or []
    titles = ["Step 2 - assess all leads on four dimensions (one call)", "Step 3 - prioritise all leads (one call)"]
    for c, t in zip(calls, titles):
        L += _show(c, t)
    if not picks and not calls:
        L += ["_(No AI calls have been run yet.)_", ""]
    return L


def lessons_section(notes: list) -> list:
    return ["## Limits and lessons from testing", "", *[f"- {n}" for n in notes], ""] if notes else []


def automation_section() -> list:
    return ["## Automating this going forward (n8n or Make)", "",
            "1. **Trigger:** a new row in the leads Google Sheet or a new company in the CRM (HubSpot / Pipedrive).",
            "2. **Enrich:** an HTTP node calls the OpenAI Responses API with the web_search tool and the account-enrichment "
            "prompt above, asking for strict JSON.",
            "3. **Check sources:** a Code node keeps a fact only if its source URL is among the pages the model opened "
            "(returned in the response), and drops everything when the identity check is not an exact match.",
            "4. **Assess and prioritise in batches:** once a day, the new and changed leads go through the assessment and "
            "prioritisation prompts together, so every lead is judged against the same definitions and alongside its peers.",
            "5. **Status by rule:** a Code node sets Outreach-ready / Needs contact enrichment / Needs account research.",
            "6. **Write back:** tier, judgements per dimension, rationale, next action and source URLs go to the sheet / CRM.",
            "7. **Tier A branch:** run the contact-enrichment prompt, verify emails with a tool such as Dropcontact or Hunter "
            "(never guessed patterns), and add the contact to the outreach sequence (e.g. lemlist) - after a human approves "
            "the row.",
            "8. **Re-check:** a weekly schedule re-runs enrichment on B / C leads to catch new triggers (move, opening, "
            "contract end).",
            "9. **Calibrate:** log reply and meeting rates per tier; when there is enough data, adjust the definitions.",
            "10. **Guardrails:** cost cap per run (about $0.1-0.27 per lead for web-search enrichment), error branch to a "
            "Slack alert, and the raw request / response stored for audit.", ""]
