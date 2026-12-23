# ResumeLens V8

ResumeLens includes a PDF resume analyzer, a four-template live resume builder, private accounts, persistent resume analysis history, personal skill-gap learning roadmaps, and an AI-assisted resume tailor.

## What's new in V8

- **Resume Tailor** accepts text-based PDF or genuine DOCX files, a job description or a job title, and optional extra target keywords.
- Generates conservative, evidence-based edits: for example, expand JS to JavaScript when the job requests JavaScript, or tighten redundant wording. It never deliberately adds an unsupported skill, employer, credential, metric or achievement.
- Compare exact keyword coverage before and after; keyword tags show added, retained and missing terms. Edit every available text block and view live text and score updates.
- Same-format DOCX downloads preserve the original document package, including tables, headings, existing fonts/styles and images. Only the XML text nodes in edited document parts change. Line/page breaks may naturally shift.
- Compatible same-format PDFs are edited on their existing pages: supported standard fonts or embedded fonts with the required glyphs, original size and color, and verified text space. PDF page previews render actual original or edited pages. Custom or incomplete fonts, overlapping text, complex layouts and scans can prevent safe in-place editing.
- Both PDF and DOCX downloads are supported. Cross-format conversion and unsafe-to-edit PDFs need explicit permission to create a reformatted copy, which reconstructs text and may lose original layout, table structure, images or fonts. It is not an exact Word/PDF conversion.
- Registered users automatically save private keyword-match summaries on generation; final export or Save final summary updates the same record. View or delete summaries in Optimization history. Guests' results are temporary.
- The original source and full edited text are never permanently retained by this feature. The browser retains the selected file and editable draft for the active page; a signed, source-bound token expires after two hours.
- Rule-based mode needs no AI key. Optional OpenAI assistance extracts phrases grounded in the job text and selects from safe candidate rewrites. It cannot insert unrestricted new resume claims. The separate four-template resume builder remains unchanged, and there is no template picker in the tailor.

## What's new in V7

- Start a roadmap from the missing skills on a current resume report, a saved analysis, or the standalone roadmap form.
- Choose which of the 22 supported skills to learn, your current experience level, 2–20 study hours per week, and a 2, 4, 6, 8 or 12-week duration.
- Generate an immediate, rule-based learning plan with weekly budgets, learning resources, practice tasks and mini-projects. No AI key or paid service is required.
- Check off milestones and see a live progress percentage. Registered users' plans and progress are saved to their private account automatically; guests can use a temporary plan with progress in the current page.
- The dashboard previews recent roadmaps. My roadmaps lists all saved plans, with View roadmap and Delete actions.
- Optional AI personalization adds bounded study tips to the rule-based milestones without changing study hours or approved resource links. If AI is unavailable, the rule-based plan still works.
- The original analyzer, analysis history, accounts, and four resume templates remain intact. A new `skill_roadmap` table is added with no changes to existing account or analysis tables.

## What's new in V6

- Choose between four visually distinct resume templates with thumbnail previews: **Professional** (navy single-column), **Modern** (purple two-column), **Minimal** (understated serif), and **ATS-friendly** (plain single-column, standard headings).
- Switch instantly between templates with one shared form. All existing fields—name, email, education, skills, projects and experience—remain intact.
- The live preview updates as you type. Blank sections disappear, and Modern expands to one full-width column if the other is empty.
- Download the selected design as a text-selectable A4 portrait PDF using your browser's **Save as PDF** print destination. Long resumes can continue onto additional pages. The screen preview is continuous; the print dialog displays actual page breaks.
- The selector is keyboard accessible and responsive for desktop, tablet and mobile.
- The original purple ResumeLens website theme, authentication, resume analysis and private analysis history are unchanged. No new database table, runtime dependency or AI key is required for V6.

The ATS-friendly layout makes text parsing easier, but no layout can guarantee an employer's ATS will parse or rank a resume correctly. Draft data is preserved while switching templates in the current page, not permanently saved when the browser closes or refreshes.

## What's new in V5

- Every successful signed-in analysis (including the built-in sample) saves its filename, job description, keyword match score, matched/missing skills, optional AI feedback, and creation time to the database.
- Dashboard cards show total reports, average score, highest score and latest score. Reports without recognized job skills have no score; the average/highest exclude them and the latest shows a dash when the latest report is unscored.
- A chronological bar chart shows the latest 20 reports; N/A means a score could not be calculated. Scores are keyword estimates, not an ATS ranking or hiring probability. Compare the same job description when measuring changes.
- The history lists the newest reports first, 10 per page, with View details and Delete actions. A successful submission redirects to a saved report so refreshing it cannot create a second record.
- Signed-in users can only access and delete their own reports. Delete requires a POST with a valid CSRF token; the dashboard asks for confirmation first.
- Guest analysis and the resume builder continue to work without an account. Guest results are not saved.

## Run in VS Code on Windows

1. Stop the old V7 server with Ctrl+C in its terminal.
2. Extract this ZIP and open the **ResumeLensV8** folder in VS Code. Keep V7 as a backup.
3. Select **Terminal → New Terminal**. In PowerShell, run `dir`. Make sure you can see both `app.py` and `requirements.txt`. Use Python 3.12 or 3.13 (recommended for compatible dependency wheels).
4. **If retaining existing V7 accounts and history**, complete the next section before initializing the V8 database. If starting fresh, skip that section.

Run these commands one at a time:

~~~powershell
python -m pip install -r requirements.txt
$env:SECRET_KEY = (python -c "import secrets; print(secrets.token_hex(32))")
python -m flask --app app init-db
python app.py
~~~

If `python` is not recognized, try `py` in place of `python` or install Python. A warning that pip.exe is not on PATH is not a problem when using `python -m pip`. For isolation, you can first create a virtual environment using `python -m venv .venv`, verify `Test-Path .\.venv\Scripts\python.exe` returns True, and then substitute `.\.venv\Scripts\python.exe` for every `python` command above. If the path is missing, use the ordinary Python commands instead or fix venv creation.

Open http://127.0.0.1:5000 in your browser. Log in with your existing account if you copied the database, or create a test account. Select **Resume Tailor** from the analyzer navigation or dashboard.

The PowerShell secret lasts for the terminal session. Generate it again in a new terminal before starting the app, or securely reuse your existing secret to preserve sessions. Changing the secret signs users out, but their accounts and history remain in the database. Never commit secrets or database files.

### Keep your existing V7 accounts and saved analysis history (default local SQLite)

The uploaded source archive does not include your personal database. V7 uses `instance/resumelens.db` by default. Stop all processes using that database first, keep the V7 copy for backup, and copy the existing database into V8.

If ResumeLensV7 and ResumeLensV8 are sibling folders and V7 uses the default database path, run these commands from the V8 folder **before** initializing its database:

~~~powershell
$oldDb = "..\ResumeLensV7\instance\resumelens.db"
$newDb = ".\instance\resumelens.db"
if (Test-Path $newDb) {
    Write-Warning "V8 database already exists; do not overwrite it."
} elseif (-not (Test-Path $oldDb)) {
    Write-Warning "Old database not found; update the path."
} else {
    New-Item -ItemType Directory -Force .\instance
    Copy-Item $oldDb $newDb -ErrorAction Stop
}
~~~

Adjust the source path if your old project is somewhere else. Do not overwrite an already-used V8 database. If V7 uses a custom SQLite database path or a write-ahead log, make a consistent backup using SQLite's backup facility and point V8 at the backed-up database. For an existing PostgreSQL deployment, use the same database connection and take a backup first.

The `init-db` command creates the new optimization summary table and any other missing tables without modifying existing account or analysis records. It is safe to run again. Do not delete your old database or run a reset command. If you initialize a fresh database without copying or connecting to the old one, you will start with empty accounts and history.

## Use AI Resume Tailor

1. Open **Resume Tailor** from the analyzer or dashboard. Sign in first if you want a history summary saved.
2. Choose the original PDF or DOCX, select **Job description** (preferred) or **Job title**, and enter the target job. A title uses a generic role profile rather than a scraped or employer-specific job posting. If a title or description contains no recognized terms, provide extra target keywords separated by commas.
3. Generate the tailored resume. The original and edited text appear side by side; proposed keywords are highlighted and scores update when you edit or restore a block.
4. Review all changes. Suggestions expand recognized abbreviations and simplify wording; they cannot know whether an ambiguous acronym or skill is factually yours. Remove incorrect suggestions and only add skills you genuinely possess. The keyword-match score measures literal target-term coverage, not a certified ATS score, hiring chance, or demonstrated expertise.
5. For PDF, request **Original page** or **Edited page** to render a selected actual page. The editable text preview is an approximation rather than an exact DOCX layout. Open the downloaded document in Word or a PDF reader to inspect every page.
6. Select **I have reviewed these edits**, then download PDF or DOCX. The same format is safest for preserving layout. If an in-place PDF edit will not fit, shorten/revert the change or check **Allow a reformatted copy**. For PDF-to-DOCX or DOCX-to-PDF downloads, the checkbox is also required because we reconstruct text in the other format; table/grid structure, images, exact style and positioning may be lost.
7. A signed-in user may select **Save final summary** to update scores and the edited block count without downloading. Downloads automatically update the summary. Go to **Optimization history** to view/delete scores and target keywords. No uploaded or generated document is available for redownload from history; keep your downloaded file.

### File support and privacy

- PDF: unlocked text-based files of 1–20 pages. A page with no selectable text needs OCR first. Forms, annotations, interactive document actions and attachments are rejected for safer processing. Text must be horizontal, use a compatible font, and fit on the original page without overlapping existing text to permit in-place edits. Rendered PDF preview and text verification are best-effort, not proof of exact visual fidelity.
- DOCX: standard Word OOXML packages. Macro/embedded-object files and external linked objects are rejected. Formatting-sensitive text such as fields, links, some tracked changes, and complex runs may be locked. The original-format export retains unchanged assets and styling. New text may naturally reflow across lines/pages.
- Upload limit: 5 MB including form data; 500 extracted text blocks and 60,000 characters. Blocks longer than 2,500 characters are locked to prevent expensive or unreliable edits. No OCR or legacy .doc support.
- No app-managed source file is written to persistent storage. The web server may temporarily buffer the upload for the request; source and draft contents are not saved in account history or client localStorage. History contains selected target keyword terms (so don't add personal data as keywords), matched terms, source format, generic role if recognized, generation mode, scores, edit count and timestamps.
- New table `resume_optimization` is additive. Existing user, analysis and roadmap data remain unchanged. Backup before migration.
- The source fingerprint and session-bound signed draft token protect exports from substituting a different document. All history routes enforce ownership, all edits/deletion/export requests use CSRF, and private responses are no-store.

### Optional AI-powered tailoring

Set `OPENAI_API_KEY` and `OPENAI_MODEL` as described in the existing optional AI section. Restart the app, then explicitly enable AI on the Resume Tailor form. This feature sends the job description/title, target keywords, and safe candidate IDs plus keyword gains to the selected OpenAI model; original resume text and files are not sent. Do not enter private information in job descriptions or extra keywords. AI can select safe rewrites and identify additional phrases literally present in the job description. It cannot generate unrestricted resume claims. The rule-based mode automatically remains available when the AI service is unavailable. The paid API was mocked in automated tests, not called live.

### Dependencies and deployment

V8 adds PyMuPDF for in-place PDF editing, rendering and reformatted PDF export; python-docx and lxml support Word documents. PyMuPDF is offered under AGPL or commercial terms; review the applicable license before distributing or hosting ResumeLens publicly (https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright). Keep document-processing dependencies updated and consider additional upload isolation, resource limits and abuse controls before enabling public uploads.

## Use the skill-gap roadmap

1. Sign in, open the analyzer and upload a text-based PDF with a relevant job description, or select the built-in sample.
2. On the analysis report, click **Generate learning roadmap**. Recognized missing skills are pre-selected. You can also start from a saved analysis on the dashboard or open **Skill roadmap** directly and choose skills manually.
3. Select skills, optionally name your roadmap, and choose your experience, weekly hours and duration. Click **Generate learning roadmap**.
4. Follow the weekly learning, practice and mini-project milestones. Open linked reference resources as needed; those sites need an internet connection and may have their own access requirements.
5. Check or uncheck completed milestones. The progress bar updates immediately and, if signed in, changes are saved to your account. The **Save progress** button is also available. Log out and return later to continue.
6. Open **My roadmaps** to find and delete saved plans. Guest plans are temporary and disappear when you leave or refresh the results page.

The roadmap estimates study time and uses the same 22 supported skill keywords as the analyzer. Keyword absence does not prove that a person lacks a skill. Adjust selections to match your experience. If the chosen budget is too short, the plan explicitly lists the incomplete or unscheduled skill paths; review weeks have no mandatory milestones. A completed plan does not certify mastery.

### Optional AI personalization

Rule-based mode works by default. To enable AI tips, configure these two environment variables in your private local terminal or hosting environment before running the app:

- `OPENAI_API_KEY`: your own secret API key (do not commit it or share it in a screenshot).
- `OPENAI_MODEL`: an available OpenAI model name supported by your API account and the Responses API.

Restart the app and opt in to AI on the roadmap form. Only selected skill names, study preferences, and milestone IDs/titles/hours are included in the roadmap AI request. The roadmap title, account identity, resume, and job description are not sent by this feature. The existing analyzer's separate AI feedback feature retains its existing behavior. Roadmap AI adds validated text tips, not new tasks or resource URLs, and falls back to the local plan if it fails. Calls may incur API charges. An IP-based request limiter applies. Automated tests use mocked AI responses, not live paid calls.

## Use the four-template resume builder

1. Open **Resume Builder** from the analyzer or dashboard.
2. Select a template. Professional is the default; Modern, Minimal and ATS-friendly are available beside it.
3. Fill in your details and switch styles. The same content remains in the form and preview.
4. Select **Download PDF**. In Chrome or Edge choose **Save as PDF**, A4 portrait, default margins/scale, disable headers and footers, and enable background graphics if needed for the Modern sidebar.
5. Inspect all pages in the print preview, then save the PDF. It contains real text rather than an image of the resume.
6. You can upload that PDF back to ResumeLens for analysis.

The print dialog may vary by browser. If working with a sensitive resume, use the built-in local Save as PDF destination rather than an online printing service.

## Test the analysis history feature

1. Sign in and select **Try sample analysis**. A 71% score should appear on the saved report.
2. Refresh the report, then open **Dashboard**. Total analyses should remain 1 if the account had no earlier reports.
3. Upload a text-based PDF resume against another job description. Confirm the dashboard cards, chart and history update.
4. Log out, log in again, and confirm your reports still appear.
5. Open a report with **View details**. Check its score, filename, job and skill lists.
6. Click **Delete** and cancel; then click it again and confirm. The report should be removed and the cards recalculated.
7. Log in to a different test account. It should not see the first account's reports. Attempting to open a copied private report URL should return 404.
8. Log out and analyze the sample as a guest. The report should work without saving to any account.
9. Confirm the four-template Resume Builder opens for both guests and signed-in users.

## Run automated tests

~~~powershell
python -m unittest -v
~~~

The 40 Flask tests use an isolated temporary SQLite database by default; they never reset your real account database. The original 29 tests still pass. The new tests cover keyword tailoring, DOCX styling and table preservation, PDF page/graphic/font preservation, embedded fonts, layout warnings, cross-format exports, manual edits, CSRF, private history, and additive database migrations. The full suite also passed on an isolated, disposable PostgreSQL server. AI tests use mocked responses. Never point tests at a real database.

To run the optional end-to-end Chromium browser tests:

~~~powershell
python -m pip install playwright
python -m playwright install chromium
python tests/browser_builder.py
python tests/browser_roadmap.py
python tests/browser_tailor.py
~~~

These six browser tests cover template switching, keyboard navigation, safe text rendering, live updates, mobile/desktop layout, empty sections, and actual one-page and multi-page A4 PDF export for all four templates, plus re-uploading an exported resume for keyword analysis. They verify the extracted text, page size and absence of website UI text, and confirm that each test line is printed exactly once. They use a separate temporary database. Three additional browser tests cover roadmap pre-selection, responsive layouts, guest progress, saved progress across refresh, dashboard links and deletion. Two additional browser tests cover the V8 guest and signed-in tailoring flows, live scores, 320–1440px layout, actual DOCX/PDF downloads, page preview and history deletion. All eleven browser tests passed. Playwright is for optional development testing only; it is not required to run ResumeLens.

## Online deployment

Use a production server and a persistent PostgreSQL database. On Render, connect the GitHub repository to a Python web service and create a PostgreSQL database. Check the database plan and its expiry before choosing it.

Set these environment variables in the hosting dashboard.

- APP_ENV = production
- SECRET_KEY = a long random secret, generated once and kept private
- DATABASE_URL = the PostgreSQL connection URL from the database provider

Build command

~~~text
pip install -r requirements.txt
~~~

Start command for the first deployment

~~~text
python -m flask --app app init-db && gunicorn app:app
~~~

For an existing V7 deployment, keep the original DATABASE_URL and take a backup first, stop the existing service or prevent concurrent schema initialization, run `python -m flask --app app init-db` once against that database, then start V8. V8 adds only the optimization summary table; future changes to existing tables require proper migrations.

Login throttling uses the client IP observed by Flask. If your host puts the app behind a proxy, verify its trusted proxy configuration. Set TRUST_PROXY_HOPS=1 only when exactly one trusted proxy overwrites forwarded IP and protocol headers and direct access to the app is blocked. Otherwise configure the correct trusted proxy handling for your host before publishing.

Production mode requires PostgreSQL and enables secure session cookies. Use HTTPS. Keep the optional OpenAI API key unset on a public demo until you have appropriate usage limits and privacy controls.

## Features and privacy

Passwords are hashed with scrypt. Forms use CSRF protection. Login and signup attempts are limited per observed IP in a shared database. The dashboard and analysis detail routes require login and enforce ownership. PDFs and full extracted resume text are not retained in the database. The filename, submitted job description, derived skills, optional generated feedback and UTC timestamp are stored until deletion. These saved fields may contain personal information; avoid including unnecessary personal data in job descriptions and filenames. Backups may retain deleted records until they expire.

The analyzer and builder remain available without an account. Builder entries stay in the browser page and can be printed to PDF. Optional analyzer AI feedback uses OPENAI_API_KEY and OPENAI_MODEL when configured and explicitly selected; no key is required for history. Feedback may contain personal information despite the prompt asking the model not to repeat it. AI calls may cost money. Use fictional data for public demos.

Roadmaps store the title, selected skills, preferences, generated tasks/tips, progress and timestamps, tied to their owner. Saved roadmap routes enforce ownership; updates and deletion require CSRF protection. Guests' roadmaps are not stored. Deleting a roadmap does not delete analysis history.

Before a public launch, review security and privacy requirements, add account recovery and email verification if needed, and protect uploads and paid API calls against abuse.
