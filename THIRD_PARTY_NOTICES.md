# Third-party components

The MIT license in this repository applies to Prospector's own code. It does not
replace the licenses of dependencies, operating-system components, external
services, or third-party data.

## Direct Python dependencies

The following license labels were read from the installed package metadata during
source preparation. Versions identify the inspected environment, not a lockfile.
Consult the license files shipped by the versions you install for the full terms.

| Package | Inspected version | License metadata |
| --- | --- | --- |
| pywebview | 6.2.1 | BSD 3-Clause |
| Pillow | 12.3.0 | MIT-CMU |
| requests | 2.34.2 | Apache-2.0 |
| PyYAML | 6.0.3 | MIT |
| openpyxl | 3.1.5 | MIT |
| pytest | 9.1.1 | MIT |
| pypdf | 6.20.0 | BSD-3-Clause |
| python-pptx | 1.0.2 | MIT |
| python-docx | 1.2.0 | MIT |
| Markdown | 3.10.3 | BSD-3-Clause |
| playwright | 1.62.0 | Apache-2.0 |

This is a direct-dependency inventory, not an exhaustive notice bundle for a
binary distribution. Dependencies may install additional components. When
distributing a packaged application, collect and include the applicable complete
license texts and notices for the actual bundled versions and their dependencies.

## Assets and system components

The repository contains local HTML, CSS, JavaScript, and an application icon.
The icon-generation script is `scripts/make_icon.py`; it draws the icon using
Pillow and attempts to use the locally installed Windows Segoe UI Bold font.
No Windows font file is included in this repository. Windows, Edge, WebView2,
and installed system fonts are not relicensed under the project MIT license.

Some application modules were adapted from other local tools in the same
workspace, as described in their source comments. The workspace alone does not
establish ownership of any externally copied material; preserve any applicable
upstream notices if additional provenance is identified.

## Services and data

The application integrates with the French company-search service, LinkedIn,
and a configurable AI provider. Their services, websites, data, and branding are
not licensed by this repository. The repository does not imply endorsement by
these services. Local customer data, account credentials, browser profiles, and
historical business exports are excluded from the source distribution.

The bundled `app/demo_snapshot/` contains an independently collected public
research example. Company records are attributed to the French company-search
API; research summaries, public business roles and model records retain their
source links and collection date. See `docs/public-demo-sources.md` for scope,
provenance and reproduction. This bundle does not imply customer relationships
or company endorsement, and the project's MIT license does not relicense
third-party website material or branding.
