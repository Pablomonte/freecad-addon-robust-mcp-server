# From the CAD to the manual

## Order

1. Regenerate the model and pass the checks.
2. Copy the FCStd to the manual's sources and note its SHA-256.
3. `export_verified_step` for the whole and for each subassembly, with its manifest.
4. `render_views`. Its `views.json` records the SHA-256 of the source: if it differs from the frozen FCStd, the figures are out of date.
5. `export_html_viewer` for what moves, embedded with an iframe and `?embed`.
6. Drawings (PDF), cutting DXF and templates; thumbnails with `pdftoppm -scale-to 420`.
7. Bill of materials: generate the table of the manual from the same list as the spreadsheet. Check quantities with `get_parts_list`.
8. Build the site in strict mode and then the PDF.

Automate each step with one command, and compare before copying: if a file did not change, leave the old one.

## Text

- One page per stage, in the order of the work: before starting, buying and cutting, mechanical assembly, electrical installation, commissioning, troubleshooting, annexes.
- Each stage states time, people and tools, and leaves room for the measured time of the first build.
- General dimensions in one table. The rest of the text refers to it: a repeated measure gets out of step.
- Figures numbered across the whole manual. Inserting one renumbers the following ones.
- Register where each picture and drawing comes from.
- After changing a dimension, search the text and the PDF for the old value.

## PDF through LibreOffice

It is enough for a manual, with these limits:

- It uses only the first font of each CSS list: name an installed one.
- It ignores most CSS on boxes: turn admonitions into one-cell tables.
- Images need explicit width and height, or they lose their proportion.
- Keep each picture and its caption in the same paragraph, or the page break separates them.
- Replace checkboxes by ☐ and ☑.
- Leave out interactive pages and iframes.

## Viewer inside the site

- With `?embed` it hides its panel, needs Ctrl for the wheel and lets the page scroll, and follows the light or dark scheme of MkDocs Material.
- It carries three.js inside: it works offline and when sent by mail.

## Electrical diagrams

The `qet` skill writes QElectroTech diagrams from code and exports them without a window.
