"""Install a dated, genuinely collected public-source research snapshot."""
import hashlib
import json
from pathlib import Path

from app import brands

BUNDLE = Path(__file__).resolve().parent / "demo_snapshot"
NOTICE = "PUBLIC RESEARCH SNAPSHOT - Collected from public sources on the date shown. AI ratings are judgements, not buying intent. Not affiliated with the companies shown."


def active():
    return brands.load().get("public_snapshot") is True


def manifest():
    return json.loads((BUNDLE / "manifest.json").read_text(encoding="utf-8"))


def populate():
    current = brands.load()
    if not current.get("is_demo"):
        raise ValueError("Only a demo brand can be reset")
    meta = manifest()
    destination = brands.ROOT / current["id"]
    # Verify every bundled path and checksum before changing the local demo.
    files = []
    for name, digest in meta["files"].items():
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Invalid snapshot file path")
        data = (BUNDLE / relative).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Snapshot checksum mismatch: " + name)
        files.append((relative, data))
    for path in (destination / "campaigns").glob("*.json"):
        path.unlink()
    for name, data in files:
        if name.as_posix() == "brand.json":
            b = json.loads(data)
            b["id"] = current["id"]
            data = json.dumps(b, ensure_ascii=False, indent=1).encode("utf-8")
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    brands._write(destination / "demo.json", {"snapshot_id": meta["snapshot_id"], "captured_at": meta["captured_at"]})


def install():
    meta = manifest()
    existing = next((bid for bid in brands._ids() if brands.load(bid).get("public_snapshot")), None)
    if existing:
        brands.set_active(existing)
        return
    b = brands.create(meta["brand_name"])
    brands.save({**b, "is_demo": True, "public_snapshot": True})
    brands.set_active(b["id"])
    populate()


def mark_workbook(wb):
    ws = wb.create_sheet("Public research snapshot", 0)
    ws.append([NOTICE])
    ws.append(["Snapshot collected at", manifest()["captured_at"]])
    ws.append(["Facts, missing information and model inferences must be reviewed before outreach."])
    ws.column_dimensions["A"].width = 110
    ws.column_dimensions["B"].width = 35
    wb.properties.description = NOTICE
