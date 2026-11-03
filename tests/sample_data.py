"""测试用的样本数据（应用本身不再预置任何 persona / 模板 / 职位）。"""
from app import templates as tpl

ROLES = [
        {"id": "office_manager", "label": "Office Manager",
         "titles": ["Office Manager", "Happiness Manager", "Office & Facility Manager", "Services généraux"],
         "pitch": "Convenience: one supplier handles machines, installation, delivery, maintenance and after-sales; "
                  "no more capsule orders or broken machines to chase; the team gets better coffee."},
        {"id": "workplace", "label": "Workplace / Facility Manager",
         "titles": ["Workplace Manager", "Workplace Experience", "Facility Manager", "Facilities Manager", "Head of Workplace"],
         "pitch": "Reliable service sized to the office, predictable monthly cost, maintenance handled, far less waste."},
        {"id": "people_hr", "label": "People / HR",
         "titles": ["Head of People", "HR", "RH", "Human Resources", "Ressources humaines", "People & Culture", "DRH"],
         "pitch": "Employee experience: quality artisanal coffee and tea as a daily perk; an on-site tasting lets the team choose."},
        {"id": "operations", "label": "Operations / Admin & Finance",
         "titles": ["COO", "Head of Operations", "DAF", "Directeur administratif et financier", "Directeur des opérations",
                    "Office & Operations Manager"],
         "pitch": "Cost and simplicity: transparent price per cup, cheaper than capsules, monthly plan without long commitment."},
    ]

PRESET_TEXT = """Persona 1: Workplace & Office Operations

Subject: A simpler coffee setup for [Company]

Hi [First Name],

I came across [Company] and wanted to reach out.

This fictional template illustrates how a supplier could introduce an office refreshment service to [Company].

All service details in this example are placeholders for a test, not commercial promises.

If this sounds relevant for [Company], you can pick a 15-minute slot that suits you here: [Calendar link]

Best,
[Your Name]

Persona 1: Workplace & Office Operations

Subject: Re: A simpler coffee setup for [Company]

Hi [First Name],

Just following up on my previous email.

This is a synthetic follow-up for [Company], used to check variable substitution without real customer or service claims.

Would it be helpful if I sent over a short overview of how the service works? Or if it’s easier, you can book 15 minutes directly here: [Calendar link]

Best,
[Your Name]
"""

PRESET_PERSONAS = [
    ("Workplace & Office Operations",
     ["Office Manager", "Happiness Manager", "Office & Facility Manager", "Services généraux", "Workplace Manager",
      "Facility Manager", "Head of Workplace", "Office & Operations Manager", "COO", "Head of Operations",
      "Directeur des opérations"],
     ["office_manager", "workplace", "operations"]),
    ("People & Employee Experience",
     ["Head of People", "HR", "RH", "Human Resources", "Ressources humaines", "People & Culture", "DRH"],
     ["people_hr"]),
    ("Finance & Procurement",
     ["CFO", "DAF", "Directeur administratif et financier", "Responsable administratif et financier",
      "Head of Finance", "Procurement Manager", "Responsable achats", "Acheteur"],
     []),
]


def preset() -> dict:
    d = tpl.empty()
    for name, titles, aliases in PRESET_PERSONAS:
        tpl.new_persona(d, name, titles, aliases)
    for c in tpl.parse(PRESET_TEXT):
        tpl.add_template(d, c, source="Preset (your templates)")
    return d
