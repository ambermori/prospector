"""Synthetic, offline prospecting scenario. Never reads private brand data."""
import json
from datetime import date, datetime

from app import brands, campaign, clients_list, leads, registry, settings, templates

NOTICE = "DEMO ONLY - Fictional companies, people and evidence. No live research, verification or AI calls."
VERSION = 1
COMPANIES = [
    ("Demo Alderworks", 180, "Paris", "Software / IT services", "J", "62", "Office equipment managed across three suppliers", "Opening a second office", "A"),
    ("Demo Cloudharbor", 95, "Lyon", "Professional services", "M", "70", "Equipment ordered ad hoc by each team", "Adding 30 workstations", "A"),
    ("Demo Meadowforge", 220, "Paris", "Software / IT services", "J", "62", "Manual inventory and a short rolling lease", "Consolidating two offices", "A"),
    ("Demo Paperhaven", 70, "Lyon", "Publishing", "J", "58", "Existing service is adequate; renewal unknown", "No dated purchase event", "B"),
    ("Demo Lanternfield", 140, "Paris", "Professional services", "M", "70", "Supplier and contract details unknown", "Hiring gradually", "B"),
    ("Demo Bramblepath", 45, "Lyon", "Design services", "M", "74", "Recently signed a three-year equipment contract", "No planned office change", "C"),
    ("Demo Quietcove", 25, "Paris", "Software / IT services", "J", "62", "Fully remote team with individually owned equipment", "No shared office planned", "C"),
    ("Demo Coppernest", 110, "Paris", "Professional services", "M", "70", "Supplier unknown; no suitable contact in the scenario", "Reviewing workspace options", "B"),
    ("Demo Willowspark", 160, "Lyon", "Software / IT services", "J", "62", "Equipment refresh planned", "New workplace lead appointed", "A"),
    ("Demo Existing Client", 80, "Paris", "Professional services", "M", "70", "Already a customer", "Excluded from prospecting", "B"),
]
PEOPLE = [("Alex Sample", "Office Manager"), ("Morgan Example", "Head of Operations"),
          ("Casey Sample", "Finance Director"), ("Robin Example", "Office Manager"),
          ("Taylor Sample", "Head of Operations"), ("Jamie Example", "Finance Director"),
          ("Drew Sample", "Office Manager"), ("Avery Example", "Head of Operations"),
          ("Jordan Sample", "Finance Director"), ("Quinn Example", "Office Manager")]


def active():
    return brands.load().get("is_demo") is True


def today():
    return date.today().isoformat()


def brand_data(bid):
    return brands._fill({"id": bid, "name": "LumaDesk Demo", "is_demo": True, "is_sample": True,
        "website": "https://lumadesk.example.invalid", "offer": "a fictional workplace equipment subscription for teams of 50-250 employees, combining desks, setup and maintenance in one monthly service",
        "facts": [{"id": "S1", "text": "Demo offer: one subscription covers equipment, setup and maintenance.", "url": "https://lumadesk.example.invalid/offer"},
                  {"id": "S2", "text": "Demo target: office-based teams with 50-250 employees preparing a move or expansion.", "url": "https://lumadesk.example.invalid/customers"}],
        "decision_topic": "workplace equipment", "setup_label": "workplace equipment setup",
        "vendor_label": "equipment supplier", "decision_roles": "Office Manager, Head of Operations or Finance Director",
        "dim_rules": brands.GENERIC_DIM_RULES + "\nDemo context: 50-250 office-based employees; moving, expanding or consolidating workspaces. Offline replay uses fixed scenario outcomes, not an AI assessment of edited criteria.",
        "report_notes": [NOTICE, "All source URLs use the reserved .invalid domain. Ratings and verification badges simulate workflow states only."]})


def pool_data():
    out = []
    for i, (name, size, city, industry, section, division, *_rest) in enumerate(COMPANIES):
        code = "12" if size < 50 else "21" if size < 100 else "22" if size < 200 else "31"
        label = registry.SIZE_LABELS[code]
        out.append({"siren": f"demo-{i+1:02}", "name": name, "size_code": code, "size_label": label,
                    "size_year": str(date.today().year), "category": "DEMO", "section": section,
                    "naf": division + ".00Z", "division": division, "division_label": industry,
                    "division_label_en": industry, "hq_address": f"Fictional office, {city}", "hq_in_area": True,
                    "site_address": f"Demo business park, {city}", "city": city, "arrondissement": "",
                    "sites": 1, "executives": [], "website": f"https://company-{i+1}.example.invalid", "imported": True})
    return out


def contact_data(i):
    name, title = PEOPLE[i % len(PEOPLE)]
    return {"name": name, "title": title, "role": f"demo-role-{i % 3}", "check": "linkedin",
            "source_url": f"https://company-{i+1}.example.invalid/team", "confirmed": False,
            "linkedin": {"status": "current", "checked_at": today(), "current_title": title,
                         "url": f"https://company-{i+1}.example.invalid/team", "evidence": "Fictional demo scenario; no LinkedIn verification performed."}}


def account_data(company, i, found=True):
    return {"siren": company["siren"], "display_name": company["name"], "website": company["website"],
            "website_check": "verified", "contacts": [contact_data(i)] if found else [],
            "primary_contact": 0 if found else -1, "status": "complete" if found else "no_contact",
            "notes": NOTICE, "source": "linkedin", "error": "", "cost": {"usd": 0},
            "linkedin_search": {"status": "found" if found else "not_found", "queries": ["Offline demo role search"]}}


def templates_data():
    data = templates.empty()
    data["variables"] = {"Your Name": "Sam Demo | LumaDesk (fictional)", "Calendar link": "https://lumadesk.example.invalid/meeting"}
    for i, (name, titles, benefit) in enumerate([
        ("Workplace", ["Office Manager", "Workplace Manager"], "spend less time coordinating equipment and repairs"),
        ("Operations", ["Head of Operations", "COO"], "bring equipment, setup and maintenance into one workflow"),
        ("Finance", ["Finance Director", "CFO"], "plan workplace costs with a predictable monthly service")]):
        p = templates.new_persona(data, name, titles)
        p["id"] = f"demo-role-{i}"
        for touch in templates.TOUCHES:
            intro = "Following up on my note about " if touch == "followup" else "I wanted to ask about "
            body = (f"Hi [First Name],\n\n{intro}workplace equipment at [Company]. "
                    f"Our fictional LumaDesk subscription helps teams {benefit}.\n\n"
                    "Would a short conversation about your current setup be useful? [Calendar link]\n\n"
                    "Best,\n[Your Name]\n\nDemo copy - not a real commercial offer.")
            templates.add_template(data, {"touch": touch, "subject": ("Re: " if touch == "followup" else "") + "Workplace equipment at [Company]",
                "body": body, "note": "Hi [First Name], I would like to connect about workplace equipment at [Company]. (Demo)"}, "Fictional demo template", p["id"])
        p["dates"] = {"email1": today()}
    return data


def scenario_index(lead):
    return next((i for i, c in enumerate(COMPANIES) if c[0] == lead["name"]), None)


def enrichment(lead):
    i = scenario_index(lead)
    exact = i is not None and i != 7
    url = f"https://company-{(i or 0)+1}.example.invalid/scenario"
    def fact(value):
        return {"value": value, "source_url": url, "check": "verified"}
    return {"match": "exact" if exact else "none", "evidence": fact("Synthetic identity match in demo fixture" if exact else "No identity match in this fictional scenario"),
            "website": fact(url) if exact else {}, "linkedin": {},
            "size": {**fact(str(lead.get("size_value", 0))), "unit": "employees"} if exact else {},
            "positioning": fact("Office-based team in the fictional scenario") if exact else {},
            "current_setup": fact(COMPANIES[i][6]) if exact else {},
            "events": [{**fact(COMPANIES[i][7]), "date": today()}] if exact and i in (0, 1, 2, 8) else [],
            "rejected": [], "notes": NOTICE}


def assessment(lead):
    i = scenario_index(lead)
    tier = COMPANIES[i][8] if i is not None else "B"
    values = {"A": ["Strong", "Strong", "Strong", "Strong"], "B": ["Moderate", "Unknown", "Unknown", "Moderate"],
              "C": ["Weak", "Weak", "Weak", "Weak"]}[tier]
    reason = {"A": "Fictional expansion and fragmented equipment management support an early conversation.",
              "B": "Plausible fit, but the fictional scenario leaves buying timing or supplier details unresolved.",
              "C": "The fictional scenario has a long contract or little need for shared office equipment."}[tier]
    facts = [{"id": "F1", "kind": "list", "fact": f"Demo scenario: {lead['name']}, {lead.get('size_value', '?')} employees", "source": NOTICE},
             {"id": "F2", "kind": "list", "fact": COMPANIES[i][6] if i is not None else "No preset scenario for this imported lead", "source": NOTICE}]
    out = {"tier": tier, "rationale": reason, "strongest_positive": "Role-specific outreach is ready to review." if tier == "A" else "Company context is available for review.",
           "main_risk_or_gap": "Supplier renewal and budget still need a real conversation.",
           "next_action": "Review the Operations template, then plan an introductory conversation." if tier == "A" else "Confirm needs and timing before prioritising outreach.",
           "borderline_note": "Preset demo rating; edited criteria do not run a live model.", "confidence": "Medium",
           "confidence_reason": "Fictional evidence only, not independently researched.", "facts": facts, "time_flags": []}
    for dim, value in zip(leads.DIMENSIONS, values):
        out[dim] = {"assessment": value, "positives": [{"signal": reason, "kind": "inference", "fact_ids": ["F1", "F2"]}] if value == "Strong" else [],
                    "negatives": [{"signal": reason, "kind": "inference", "fact_ids": ["F2"]}] if value == "Weak" else [],
                    "gaps": ["Confirm in a real customer conversation."]}
    return out


def contacts(lead):
    i = scenario_index(lead) or 0
    ct = contact_data(i)
    return {"people": [{**ct, "check": "verified", "email": f"person-{i+1}@example.invalid", "decision_maker": True}], "generic": {}, "notes": NOTICE}


def record(kind, rows, output):
    filename = f"demo-{kind}.json"
    at = datetime.now().isoformat(timespec="seconds")
    raw = {"model": "offline-demo (no AI)", "instructions": NOTICE,
           "prompt": NOTICE + "\nLeads and facts:\n" + json.dumps(rows, ensure_ascii=False),
           "tools": [], "schema": {}, "output": json.dumps(output, ensure_ascii=False),
           "queries": [], "sources": [], "citations": []}
    brands._write(brands.raw_dir() / filename, {"demo_record": raw})
    return {"raw": filename, "kind": kind, "at": at, "usd": 0, "seconds": 0}


def populate():
    """Replace only the active synthetic brand's files; never deletes directories."""
    b = brands.load()
    if not b.get("is_demo"):
        raise ValueError("Only the demo brand can be reset")
    for path in brands.campaigns_dir().glob("*.json"):
        path.unlink()
    brands.save(brand_data(b["id"]))
    pool = pool_data()
    brands._write(brands.path("templates.json"), templates_data())
    settings.save({**settings.defaults(), "target": 8, "departments": [], "size_codes": ["12", "21", "22", "31"]})
    clients_list.save({"items": [{"name": pool[-1]["name"], "siren": ""}], "updated_at": today()})
    c = campaign.new_campaign()
    c["pool"] = pool
    c["pull"] = {"kept": len(pool), "total_api": 0, "skipped": 0, "complete_pull": True, "params": {}, "pulled_at": today(), "imported": len(pool)}
    c["accounts"] = {co["siren"]: account_data(co, i, found=i < 7) for i, co in enumerate(pool[:8])}
    campaign.save(c)
    d = {"mock": [], "real": {}, "assess_calls": {}, "start_with": {}, "assess_rules": {}}
    for i, co in enumerate(pool[:8]):
        row = {"id": f"demo-lead-{i+1}", "name": co["name"], "segment": "Company", "size_value": COMPANIES[i][1],
               "size_unit": "employees", "location": co["city"], "vendor": "Fictional supplier", "notes": COMPANIES[i][7], "source": NOTICE}
        row.update(enrich=enrichment(row), assess=assessment(row), calls=[])
        if i in (0, 1, 3, 4, 5, 6):
            row["contacts"] = contacts(row)
        d["mock"].append(row)
        d["real"][co["siren"]] = {"enrich": enrichment(row), "assess": assessment(row), "calls": []}
    for which in ("mock", "real"):
        rows = d["mock"] if which == "mock" else [{**row, "id": pool[i]["siren"]} for i, row in enumerate(d["mock"][:7])]
        start = [{"id": x["id"], "reason": "Strong fictional workplace expansion scenario."} for x in rows if x["assess"]["tier"] == "A"]
        d["start_with"][which] = start
        d["assess_calls"][which] = [record(f"{which}-assessment", rows, {"leads": [{"id": x["id"], **x["assess"]} for x in rows]}),
                                    record(f"{which}-prioritisation", rows, {"leads": [{"id": x["id"], "tier": x["assess"]["tier"]} for x in rows], "start_with": start})]
        d["assess_rules"][which] = brands.criteria_hash(brands.load())
    for row in d["mock"]:
        row["calls"] = [record(f"enrich-{row['id']}", [row], row["enrich"])]
    leads.save(d)
    brands._write(brands.path("demo.json"), {"version": VERSION})


def install():
    """Create once; collisions with personal brand IDs are left untouched."""
    existing = next((bid for bid in brands._ids() if brands.load(bid).get("is_demo")), None)
    if existing:
        brands.set_active(existing)
        return
    b = brands.create("LumaDesk Demo")
    brands.save(brand_data(b["id"]))
    brands.set_active(b["id"])
    populate()


def apply(api, kind, job, which="mock", ids=None, order=None, limit=None, target=None):
    """Replay local fixture outcomes. No browser, HTTP client or model is constructed."""
    job.say(NOTICE)
    if kind == "draft":
        b = brand_data(brands.active_id())
        job.result = {"draft": {"brand": b, "personas": [], "dropped": 0}}
    elif kind == "pull":
        pool = pool_data()
        selected = [c for c in pool if c["size_code"] in api._s["size_codes"] and
                    (not api._s["sections"] or c["section"] in api._s["sections"]) and c["division"] not in api._s["excluded_divisions"] and
                    (not api._s["departments"] or ("75" if c["city"] == "Paris" else "69") in api._s["departments"])]
        api._c["pool"] = selected
        api._c["pull"] = {"kept": len(selected), "total_api": 0, "skipped": 0, "complete_pull": True, "params": {}, "pulled_at": today(), "imported": len(selected)}
        campaign.save(api._c)
        job.result = {"summary": f"Offline demo: {len(selected)} fictional companies match your filters."}
    elif kind in ("find", "web"):
        pool, allowed = api._allowed_order(order)
        done = 0
        for sid in allowed:
            if job.cancel.is_set() or (limit and done >= limit) or (target and sum(a.get("status") == "complete" and not a.get("removed") for a in api._c["accounts"].values()) >= target):
                break
            old = api._c["accounts"].get(sid)
            if kind == "find" and not api._li_pending(old):
                continue
            if kind == "web" and (old or {}).get("status") == "complete":
                continue
            co = pool[sid]
            i = next((i for i, c in enumerate(pool_data()) if c["siren"] == sid), 7)
            found = i != 7 or kind == "web"
            api._c["accounts"][sid] = account_data(co, i, found)
            job.say(f"Demo search: {co['name']} - {'fictional contact found' if found else 'no suitable contact in scenario'}")
            done += 1
        campaign.save(api._c)
        job.result = {"summary": f"Offline demo: processed {done} companies; no LinkedIn or web access."}
    else:
        d = leads.load()
        rows = api._lead_set(d, which)
        changed = 0
        for row in rows:
            if job.cancel.is_set():
                break
            if ids and row["id"] not in ids:
                continue
            if kind == "contacts" and not (leads.tier(row) == "A" and leads.status(row) == "contacts"):
                continue
            if kind == "enrich":
                value = enrichment(row)
                api._set_lead(d, which, row["id"], enrich=value, calls=[record(f"enrich-{row['id']}", [row], value)])
            elif kind == "contacts":
                api._set_lead(d, which, row["id"], contacts=contacts(row))
            elif kind == "assess":
                api._set_lead(d, which, row["id"], assess=assessment(row))
            changed += 1
        if kind == "assess":
            updated = api._lead_set(d, which)
            d["start_with"][which] = [{"id": x["id"], "reason": "Preset fictional scenario."} for x in updated if (x.get("assess") or {}).get("tier") == "A"]
            d["assess_calls"][which] = [record(f"{which}-assessment", updated, {"leads": [{"id": x["id"], **(x.get("assess") or {})} for x in updated]}),
                                        record(f"{which}-prioritisation", updated, {"start_with": d["start_with"][which]})]
            d["assess_rules"][which] = brands.criteria_hash(brands.load())
        leads.save(d)
        job.result = {"summary": f"Offline demo: {kind} replayed for {changed} leads. Preset results; no AI calls."}
    job.done = job.total
    job.say((job.result or {}).get("summary", "Offline demo complete."))


def mark_workbook(wb):
    ws = wb.create_sheet("DEMO - fictional data", 0)
    ws.append([NOTICE])
    ws.append(["All research states and ratings are simulated. Do not use these contacts for outreach."])
    ws.column_dimensions["A"].width = 120
    wb.properties.description = NOTICE


def source_text(url):
    lines = [NOTICE, "", "Demo source: " + str(url), "", "This is a local scenario card, not a website or LinkedIn profile."]
    for i, c in enumerate(COMPANIES):
        if f"company-{i+1}.example.invalid" in str(url):
            lines += ["", c[0], f"{c[1]} employees; {c[2]}; {c[3]}", "Current setup: " + c[6], "Scenario event: " + c[7],
                      "Fictional contact: " + " - ".join(PEOPLE[i])]
    if "lumadesk.example.invalid" in str(url):
        lines += ["", brand_data("preview")["offer"]]
    return "\n".join(lines)
