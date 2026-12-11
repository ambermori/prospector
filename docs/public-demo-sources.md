# Public research snapshot

This dataset was collected by Prospector on **11 December 2026**. The exact timestamp, models, registry parameters and snapshot checksums are in [manifest.json](../app/demo_snapshot/manifest.json) and [provenance.json](../app/demo_snapshot/provenance.json).

## What was actually run

The company pool was fetched with `app.registry.pull` from the [French company-search API](https://www.data.gouv.fr/dataservices/api-recherche-dentreprises/). The query selected active independent SMEs with Paris establishments, employee ranges 50–99, 100–199 and 200–249, and sectors J/K/L/M/N, excluding divisions 75/78/80/81. After the application's address and division filtering, **1,259 company records** remained, spanning **19 industries and all 20 Paris districts**. Registry headcount ranges retain the original reference year; they are not current headcount estimates.

Six separately researched companies were added to that pool: Qonto, Alan, Pennylane, Pigment, Swile and Malt. They form an explicit public shortlist and need not satisfy the SME pool's headcount filters. Published employee numbers can describe a global company rather than the Paris office. No registration identifier was invented for these imported shortlist records.

The app's existing `brand_draft.draft` collected the brand description from [Manutan's public brand page](https://www.manutan-group.com/en/our-brands/our-distributor-brands/manutan). Existing `lead_ai.enrich_account` and `lead_ai.find_contacts` functions searched company facts and public business roles. Existing `lead_ai.assess_and_prioritize` then ran the qualitative assessment and prioritisation on those facts. The **15 actual model calls** are retained as request/response JSON under [app/demo_snapshot/raw](../app/demo_snapshot/raw), including the original probe for Qonto. Requests contain no authentication headers or API keys.

## How to inspect the evidence

In **Lead prioritisation**, expand a company to compare sourced facts, positive and negative signals, missing information and the proposed next action. Open its enrichment or assessment record to inspect the actual prompt, model, search activity and returned output. Each cited source links to the original public page. The dataset preserves the original model judgements, including uncertain or debatable conclusions; a tier is not a fact about the company's purchasing intent.

For example, the collected material includes [Qonto's newsroom](https://qonto.com/en/press), [Pennylane's workspace account published by WeWork](https://www.wework.com/ideas/community-stories/member-spotlight/why-a-mostly-remote-fintech-is-growing-its-paris-office-to-700-desks), and [Pigment's company publication](https://www.pigment.com/fr/blog/pigment-annonce-levee-de-fonds-250-millions-serie-e). Source content and roles can change after collection. A source marked as checked means its URL occurred in the search response; it does not guarantee every statement or current employment has been independently established.

## What is an example rather than a real relationship

The four companies in the exclusion list are arbitrary filtering examples, **not claimed customers** of Manutan or the project author. Outreach templates are authored illustrative drafts, not statements from Manutan, and no message has been sent. Public role names and source links are included for evidence inspection; private emails, login cookies and credentials are not part of the installed snapshot. Current employment was not checked using a logged-in LinkedIn session. Undisclosed vendors, budgets and procurement dates remain unknown.

## Saved results and live operations

Installing and browsing the snapshot makes no model calls. Editing templates and exporting saved results work without a key. Pulling the company pool runs the actual registry query; new AI enrichment or assessment runs the actual configured model and requires your API key. LinkedIn automation requires your own login. Missing configuration produces an error and leaves saved research intact; there is no synthetic replay of a successful search.

To reproduce the collection after configuring the application, run:

```powershell
python scripts/collect_public_demo.py
python scripts/package_public_demo.py
```

Collection uses the configured paid AI service and public websites. It writes to the isolated `temp/live-capture` directory and reuses completed captures there; it never uses your active brand or customer list. Packaging writes only the reviewed public bundle, verifies that the configured key does not occur in the raw records, and records SHA-256 checksums. To collect a new dated run, first rename the existing capture directory so that it is preserved rather than reused.

Company data is attributed to the public register and linked publishers. The project's code license does not relicense third-party website content, names or branding. This independent example is not endorsed by the organisations shown.
