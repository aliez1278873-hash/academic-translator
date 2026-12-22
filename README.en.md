# Academic PDF reader

[中文](README.md) · [Desktop guide in Chinese](DESKTOP.md) · [Build notes](BUILD.md)

I often go back to the same sentence after studying a figure. This reader keeps the original English page on the left and places Chinese translations on the right. Click a translated paragraph to find the passage it came from.

![A sample paper beside its local Chinese translation](docs/reader.png)

The screenshot uses a synthetic paper and the local model. The browser and Electron apps share the same reader.

## Reading

Open a PDF with selectable text. Select a sentence for a quick translation or choose **正文翻译** in the sidebar for parallel reading. Use **展开全文** to read text that would overflow its box. Notes, highlights and reading position stay on the device.

- The default engine is the bundled [OPUS-MT English to Chinese model](academic-translator/backend/models/argos-en-zh-1.9/NOTICE.md). In the screenshot it translated “Model evaluation” as “示范评价” instead of “模型评估”. Check short headings and technical terms against the original.
- DeepSeek is optional. It receives selected passages and any surrounding context you enable. Charges may apply. Some network failures trigger local fallback. Use the local engine for confidential drafts.
- Run OCR on scanned pages first. The reader tries to preserve charts and tables while translating their captions. Check numbers and split footnotes against the source, particularly on pages with wrapped text.

## Run locally

Use Python 3.12, Node.js 24 and PowerShell on Windows. From the repository root, start the shared backend and frontend. Open the local address printed by the script. Press Ctrl+C to stop.

~~~powershell
$base = '.\academic-translator'
py -3.12 -m venv "$base\backend\.venv"
$py = "$base\backend\.venv\Scripts\python.exe"
& $py -m pip install -r "$base\backend\requirements-dev.txt"
npm ci --prefix "$base\frontend"
.\start.ps1
~~~

To package the Electron app, continue in the same shell.

~~~powershell
& $py -m pip install pyinstaller
npm ci --prefix "$base\desktop"
npm run dist:win --prefix "$base\desktop"
~~~

## Why the expand button kept flickering

The first replay ran for over 50,000 frames without reproducing the issue. The missing variable was the Windows motion preference. In reduced motion mode a global rule still applied a 0.01 ms transition. The reader changed the font size, measured the previous layout and changed its mind on the next frame.

Setting the transition duration to zero in that mode stabilized [the measurement](academic-translator/frontend/src/components/PdfViewer/TranslationPaper.tsx). Paragraphs that genuinely overflow can still be expanded.

| Desktop check | Observation |
| --- | --- |
| [13 blocks at 12 locations](docs/display-check.csv), identical text and about 0.55 seconds per block in each build | Total changes in button visibility fell from 990 to 0 |
| Two motion preferences and three cache states, at least 30 seconds each | 78 windows and 345,586 sampled frames without repeated toggles |
| [Four pages reopened after restart](docs/cache-check.csv), one visible page at a time | All 35 translations matched, no upstream request attempts |

These are R2 measurements for those inputs and viewports. Newly visible neighboring pages can still trigger requests. The repository includes aggregate observations only.

## Tests and source

~~~powershell
Push-Location "$base\backend"
& .\.venv\Scripts\python.exe -X utf8 -m pytest -q
Pop-Location
npm test --prefix "$base\frontend"
npm run build --prefix "$base\frontend"
node --test verify/r2_tables.mjs verify/r2_figures.mjs verify/r2_links.mjs verify/r3/tests/p1_layout.mjs
~~~

[Page analysis](academic-translator/frontend/src/services/pageLayout.ts) decides which regions to translate. The [translation service](academic-translator/backend/app/services/translation_service.py) handles engine selection and caching. [Offline checks](verify/r3/) trace source text into translation requests. Some require separate PDFs and build artifacts. Codex assisted with implementation and tests. Desktop reading sessions supplied the failure cases.
