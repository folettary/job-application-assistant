# Tailor: application assistant

A private, single-user app for a deliberate job search. She keeps one detailed profile, and for each
job she picks the app drafts a tailored resume, cover letter and answers to that application's own
questions. She reviews, edits and approves every piece. Nothing is ever submitted by the app.

Runs locally on a Mac; all data stays in `data/assistant.db` on that Mac.

## Start it

1. It needs Python 3.10 or newer. macOS ships 3.9, so install a newer one with [Homebrew](https://brew.sh): `brew install python@3.12`.
2. In Terminal:
   ```bash
   git clone https://github.com/folettary/job-application-assistant.git
   cd job-application-assistant
   ./run.sh
   ```
   The first run sets things up (about a minute). The app opens at http://localhost:8765.
3. Go to **Settings** and paste an Anthropic API key (create one at console.anthropic.com → API Keys).

## How she uses it

1. **My profile**: import her current resume (PDF, Word or pasted text). Claude turns it into a
   structured profile: roles, accomplishments with metrics, skills, education. She reviews it and adds
   anything the resume left out. More detail here means better drafts.
2. **Answer bank**: her standard answers (work authorization, sponsorship, salary, start date...).
   These are used word for word on every application.
3. **Jobs → Add job**: paste the job link and click **Fetch posting & questions**.
   - Greenhouse, Lever, Ashby: the posting and every custom application question are pulled in.
   - Workday, iCIMS: the posting is pulled in where possible; their questions only appear after
     signing in to that employer's portal, so she pastes them in when she gets there.
   - Any other site: Claude reads the page and picks out the posting and its questions (needs the API key).
   - Indeed, LinkedIn and other job boards block apps: press Cmd+A, Cmd+C on the listing and use
     "Paste the whole page", or follow the listing's "Apply on company site" link.
4. For each job: **Overview** shows how she fits and any gaps. **Resume**, **Cover letter** and
   **Form answers** each get a draft that she edits directly or asks Claude to revise.
   - Every resume bullet shows which profile accomplishment it came from.
   - Anything that goes beyond her profile is flagged, and she can't approve until she has checked
     or removed each flag.
   - Any edit sends the item back to "Needs review". Version history keeps every version.
5. **Apply**: once approved, download the resume and cover letter (.docx) and copy each field
   (contact info, work history, education, answers) into the employer's form, with tips per system.
   She submits it herself, then clicks "I've submitted it" to track it.

## Suggested jobs ("For you")

Tailor looks for new openings that fit her profile, about twice a day while it's running, and lists the best
ones (at most 30) under **For you**. She sets **Preferences**: the roles she wants, home and how far she'd commute,
remote / hybrid / on-site, minimum pay, job type, how recent, words or companies to skip, and a note in her own words.
Nothing is applied to automatically: she picks a job, clicks **Start application**, and it becomes a normal job with
the full posting and its application questions.

Where the jobs come from (public APIs offered for this, no scraping):
- **Companies she follows**: paste a careers page; Greenhouse, Lever and Ashby job boards are read from their public
  job board APIs. These also bring every application question in when she starts.
- **The Muse**: public jobs API, no key needed (near home and remote).
- **Remotive**: public remote-jobs API. Called at most every 6 hours, and each listing links back to Remotive, as their terms ask.
- **Adzuna** (optional, free key in Settings): the broadest source, and it searches by distance from home.

Her hard preferences (distance, work style, pay, job type, skip list) are applied in code. Distances use OpenStreetMap
place lookups, cached and kept to one a second. With an Anthropic API key, Claude (Haiku) then reads each remaining
posting against her profile, scores the fit, says why in a sentence, and lists real gaps. Without a key, jobs are
ranked by a keyword match with her titles and skills. When she passes on a job she can say why, and Claude takes
that into account next time.

## Models

- Drafting: `claude-opus-5-5` (override with `JAA_DRAFT_MODEL`)
- Reading resumes and postings: `claude-haiku-5-5` (override with `JAA_EXTRACT_MODEL`)

Drafts use structured outputs, and a code check flags any resume bullet that doesn't cite a real
profile accomplishment.

## Development

```bash
pip install -r requirements.txt pytest
python -m pytest
```


## Open it like a regular Mac app

Run this once in Terminal:

```
cd ~/StudioProjects/job-application-assistant && git pull && ./mac/install.sh
```

That puts **Tailor** in Applications, so it shows up in Launchpad and Spotlight, and you can drag it to the Dock. Double-clicking it:
- gets the newest version (it skips this if you've changed files yourself),
- starts Tailor, or reuses it if it's already running (restarting it after an update),
- opens Tailor in your browser.

The first start takes a minute while it installs packages. Tailor keeps running quietly in the background until you restart the Mac. If something goes wrong, the details are in `~/Library/Logs/Tailor.log`.

## Chrome extension: fill application forms

The `extension` folder is a small Chrome extension that fills an application form with what she has approved in Tailor.

**Install (once):**
1. Open `chrome://extensions` in Chrome.
2. Turn on **Developer mode** (top right).
3. Click **Load unpacked** and choose the `extension` folder inside `~/StudioProjects/job-application-assistant`.
4. Pin Tailor from the puzzle-piece menu so its icon stays in the toolbar.

After a `git pull` that changes the extension, click the reload arrow on Tailor's card in `chrome://extensions`.

**Use:** with Tailor running (`./run.sh`), open a job's application page and click the Tailor icon.
- On a new posting: **Save this job to Tailor**.
- After signing in or moving to a later page (Workday and similar): **Add questions from this page**, then draft answers in Tailor.
- **Fill this page** shows every value it plans to use. Edit or untick anything, then fill. Filled fields get a purple outline.
- **Attach Resume** puts the approved .docx into the upload box when the site allows it.

**How it decides:** Claude reads every field on the page, whatever the site, and works out what each one asks. It matches questions to her approved answers and answer bank by meaning, flips yes/no when a form asks the other way round, and fits the answer to a checkbox, dropdown, radio button or text box. Answers it isn't sure about appear under "Check these" unticked. Questions nothing answers appear under "Needs your answer"; what she types there can be saved to her answer bank for next time. Without an API key only contact details are filled.

**Rules built into the code:**
- Only approved resume, letter and answers are used.
- It never clicks Submit, Next or any button. She submits.
- Voluntary demographic (EEO) questions, agreements and signatures are never filled.
- For dropdowns and radio buttons it only picks one of the real choices.
- The app only answers this Mac's browser and the extension (other websites are refused).

**Limits:** Workday-style custom dropdowns, date pickers and drag-and-drop uploads sometimes need a manual click. When a form sits inside a box from another site (for example Greenhouse on a company page), the popup asks Chrome for permission for that site.
