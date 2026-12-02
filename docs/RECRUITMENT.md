# Recruitment (AI-powered)

The agent runs the funnel: it reads and scores resumes, runs the mock test and the interview, and emails candidates. HR sets up openings, watches the board, **reviews every interview that is below the mark or flagged** (nobody is rejected on an interview score alone), and can make the final selection themselves (`HRM_AUTO_SELECT=false`).

## 1. Job openings

HR creates openings under **HR → Job openings**. Each has a title, department, location, minimum experience, offer CTC, number of openings and **required skills**.

The job description is stored in a shape the ATS requirement parser reads cleanly:

```
<summary>
Responsibilities: ...
Required skills: Python, FastAPI, PostgreSQL, ...
Experience: 2+ years in a similar role.
```

* Keep the required skills to real must-haves; they drive the resume score.
* Avoid either/or pairs like "FastAPI or Django". The scorer treats them as two separate requirements.
* Closing an opening hides it from the careers page. Existing applications continue.
* On the very first start, openings are seeded from `catalog/roles.json`.

## 2. Resume screen: reading the resume and the employer fit score

`services/screening.py`, using `engines/ats.py`, `engines/ats_employer.py` and `engines/ocr.py`.

* **Upload checks**: PDF, DOCX, TXT, MD, or a scan/photo (JPG, PNG) up to `HRM_MAX_UPLOAD_MB`. The file's bytes are checked (`%PDF`, `PK`, JPEG/PNG signatures), not just its extension. One application per role per email.
* **Reading the file** (the report says how it was read: `text`, `columns` or `ocr`):
  - **Two-column PDFs** are detected from the position of every character and read column by column, so the left sidebar (skills, education) is not interleaved with the right column (experience).
  - **Scanned PDFs and photos** are read with text recognition (OCR): Tesseract on the server by default, or Amazon Textract (`HRM_OCR=textract`). Up to `HRM_OCR_MAX_PAGES` pages (default 4). Nothing is stored except the original file.
  - **Missing headings / lost line breaks**: when a resume has no recognisable Experience or Projects heading, the sections are rebuilt from the content itself (date ranges, job lines, bullets), so a good candidate is not rejected because of formatting.
* **Extraction**: sections (contact, summary, experience, projects, education, skills, certifications), canonical skills and likely roles. This also feeds the onboarding prefill.
* **Employer fit score (0–100)**, compared against the opening (`HRM_ATS_SCORING=employer`, the default). The same four categories the ATS engine measures, with weights for a hiring decision:

| Category | Employer fit | Job-seeker ATS (`HRM_ATS_SCORING=ats`) | What it measures |
|---|---|---|---|
| Skills & keywords | 40 | 30 | Coverage of the role's required skills and job-description keywords |
| Experience & projects | 45 | 35 | Relevant work, quantified impact, years versus the minimum |
| Structure | 10 | 20 | Contact details, standard sections, parseability |
| Writing quality | 5 | 15 | Action verbs, clarity, length |

  The format-based ATS score is still kept in the report as feedback for the candidate.

  Measured on the same Backend Developer resume:

| Same content, formatted as | Employer fit | Old ATS score |
|---|---|---|
| Normal resume | 80 | 83 |
| Section headings removed | 75 | 39 |
| One paragraph (line breaks lost) | 80 | 34 |
| Two-column PDF / scanned PDF / phone photo | 80 / 80 / 80 | could not be read |
| Weak resume + pasted keyword list | 34 | 40 |

* `score >= ` the resume pass mark (75, or the calibrated value, see section 9): `test_pending` and the **mock test invite** email.
* Below the mark: `ats_rejected` and a polite **rejection** email with the main reason.
* The candidate sees the breakdown, the skills found, the skills missing and how to improve.

## 3. AI written assessment (mock test)

`services/assessment.py`, using `engines/mock_test.py`.

* **Questions**: role-specific MCQs chosen by topic relevance from the role's skills and description, plus aptitude, reasoning and verbal questions.
  - The bank has **489 multiple-choice questions in 32 topics** (it had 265 in 26), plus the aptitude and code-reading banks. Every topic that had fewer than ten questions was deepened.
  - **Non-technical roles** now get real role knowledge: HR recruitment, HR operations, sales, finance and accounting, Indian taxation and business analysis.
  - With an LLM key, missing skills get freshly generated questions.
* **No repeats**: every question served is logged (`test_question_log`). A candidate never gets a question they saw in an earlier test while the bank has others, and the least-served questions are picked first, so answers shared between candidates are worth little.
* **Timer**: kept on the server from `started_at`; answers are autosaved; after the deadline plus grace only the autosaved answers count.
* **Integrity**: the answer key never reaches the browser; tab switches and copy attempts are counted; **camera monitoring** (section 6).
* **Pass**: at least the test pass mark (70%) means `interview_pending` and the interview invite email. Below that, `test_rejected` and a rejection email.

## 4. AI interviewer and how answers are judged

`services/interview.py`, using `engines/interview_judge.py`, `interview_keypoints.py`, `interview_role_bank.py`, `interview_job_context.py`.

* **Questions** come from the opening, its skills and the candidate's level (from years of experience):
  - **Job-fit questions** quote the opening itself (its responsibilities, skills, experience level).
  - Technical roles get technical, design and troubleshooting questions and **coding problems** (section 4a).
  - **Non-technical roles** (HR, sales, finance, business analysis) get role-knowledge questions instead of system design and code.
* **Answering**: the interviewer reads each question aloud; the candidate types or speaks the answer; answers are autosaved.
* **Scoring against model key points**. Every question has the points a strong answer must make, like an interviewer's scoring guide:
  - technical questions have their own key points (what a correct answer contains);
  - behavioural and situational questions use their topic's guide (a specific situation, the candidate's own actions, a measured result, the reasoning, what they learned).
* **Who judges**:
  - **AI judge (main judge when `HRM_LLM_API_KEY` is set)**: one call reviews every answer against its key points and returns which points were made, any factual errors and a score. Answer score = **80% AI + 20% key-point rules**.
  - **Key-point rules (always run)**: coverage of the key points plus a small share for clarity. Off-topic answers, very short answers, reused answers and generic answers with no specific detail (no project, tool, date or number) are capped low.
  - Measured: a correct, concrete answer to a Spark question scores 85+; a fluent buzzword answer ("I led the architecture… best practices… trade-offs… delivered value") scores 20–40.
* **HR review instead of automatic rejection** (`HRM_INTERVIEW_REVIEW=flagged`, the default). The interview goes to `interview_review` and the candidate gets a "thank you, we are reviewing" email when any of these is true:
  - the score is below the interview pass mark;
  - the AI judge and the rules disagree by 25 points or more;
  - some code could not be executed;
  - camera monitoring raised warnings or stopped the interview; 3+ tab switches or pastes;
  - `HRM_INTERVIEW_REQUIRE_AI=true` (default in production) and the AI judge was not available.

  HR opens the candidate, reads every answer with the key points it made or missed (and the AI's reasons, factual errors and hidden-test results), then **Clear interview** (normal pass route) or **Reject** (rejection email). The reason is kept in the audit log. Nobody is rejected on an interview score alone.
* **Pass with no flags**: `selected` plus the selection email when `HRM_AUTO_SELECT=true`; otherwise `interview_passed` and HR decides.

### 4a. Coding problems: run against hidden tests

`engines/code_runner.py`, `engines/sandbox.py`, `engines/coding_tests.py`.

* The candidate sees the problem and examples, and can press **Run sample tests** (the first two cases).
* On submit, the server runs the **hidden suite**: every hand-written case, six random cases and one **large input** that an O(n²) or exponential solution cannot finish in time. SQL answers also run on a second, different data set, so a query that hard-codes the visible answer fails.
* Expected answers never leave the server: the sandbox returns only the program's outputs, and the portal compares them.
* Languages run: **Python, JavaScript and SQL**. Java and C++ answers are reviewed by the AI judge and flagged for HR (not executed).
* Coding answer score: **70% hidden tests + 30% AI code review** (without AI: 85% tests + 15% static review).
* Sandbox: separate process per run, empty environment, CPU/memory/file-size limits, no new processes, no network or file access (Python audit hook; Node permission model and an empty context), 2 s per case and an early stop after two time-outs. On AWS it runs in the **code-runner sidecar** container (`HRM_CODE_RUNNER=service`): no secrets, read-only file system, no Linux capabilities.

## 5. Competency scorecard, SWOT and benchmarking

`services/evaluation.py`. Everything is derived from the evidence already measured, with no extra LLM call, so every number can be traced to its source.

| Competency | Evidence |
|---|---|
| Domain knowledge | Role-topic mock-test score + interview technical accuracy |
| Technical understanding | Resume skill match + interview technical accuracy + role-topic test score |
| Problem solving | Interview problem solving + aptitude and reasoning score |
| Communication | Interview communication + resume writing quality |
| Experience relevance | Resume experience and projects category |

* **SWOT**: competencies scoring 75 or more are strengths and those under 55 are development areas. Topic results add detail. Missing skills become opportunities (training). Below-minimum experience and integrity signals become concerns.
* **Benchmarking** (**HR → Benchmarking**): every candidate for a role who reached the test, ranked by overall score. Each competency is coloured against the role average.

## 6. Camera monitoring and integrity flags

`services/proctor.py` and `static/js/proctor.js` (ported from Job-Hunting-Agent). On by default (`HRM_PROCTORING=camera`).

* Before the test or interview starts, the candidate turns on the camera and microphone and passes a face and lighting check; the assessment runs fullscreen. The server refuses to start an assessment without it.
* During the assessment an on-device face detector checks every ~1.2 s for: no face, more than one face, face too far or partly out of view, poor lighting, a phone or second screen in view, the camera or microphone stopping, leaving the tab and leaving fullscreen.
* **No video or audio leaves the candidate's device.** Only the type of event (for example `multiple_faces`) is sent and stored.
* The page sends a heartbeat every 10 s; if none arrives for 60 s, monitoring is marked lost.
* Repeated frames of one problem count as one incident (10 s window). The `HRM_PROCTOR_TERMINATE_AFTER`-th warning (default 3) ends the assessment: it is graded on the answers saved so far and flagged. An interview stopped this way always goes to HR review.
* HR sees every event with its time under **Camera** in the candidate drawer.
* Production serves the detector files from the portal itself (`/proctor-assets/`, downloaded and hash-checked when the Docker image is built), so assessments do not depend on a public CDN.

Other flags for human review (never automatic rejections):
* 3 or more tab switches in the test or interview
* copy attempts in the test
* 3 or more pasted interview answers
* a test closed by the timer
* a very fast high score: under 8 seconds per question with 80% or more

## 7. Recruitment intelligence (feedback loop)

`services/performance.py`. After people join, managers and HR record check-ins at 3, 6 and 12 months. **HR → Performance** correlates each recruitment signal (ATS, test, interview, each competency) with the average on-the-job rating for hires made through the portal. Over time this shows which assessment parameters actually predict success **at Kairoz**, so pass marks and question mixes can be tuned. At least 3 reviewed hires are needed per signal, and results become meaningful from about 20.

## 8. Resume drive and bulk screening (HR-uploaded resumes)

`services/bulk_screening.py`, `services/sharepoint.py`. **HR → Hiring pipeline → Resume drive & screening**.

1. **Collect resumes per opening**, in either of two places:
   * the opening's **portal resume folder** – always available. Choose files, choose a whole folder, or drag and drop. Files are kept in the portal's own storage under `resume-folders/<opening key>/` – a private, encrypted **S3** prefix on AWS (`data/files` locally). The same file is never added twice. Large folders are uploaded in batches automatically;
   * the opening's **SharePoint folder** `HR Resumes/<Opening title> (<key>)/` – optional, when SharePoint is connected; click **Sync from SharePoint**. Resumes uploaded to the portal folder are copied there too (if that copy fails, the portal copy is still screened).
   Each file is screened once.
2. **Initiate screening.** Every new resume is read; the candidate's name, email and phone are taken from it. A resume with no email is held as **Email missing** until HR adds one. A resume for someone who already applied to the same opening is marked **Already applied**.
3. **The rounds run on their own**, exactly like the careers portal:
   * resume score ≥ `HRM_ATS_PASS_SCORE` → the mock test link is emailed;
   * test ≥ `HRM_TEST_PASS_PERCENT` → the interview link is emailed;
   * interview ≥ `HRM_INTERVIEW_PASS_SCORE` → **Selected**, and a congratulations email goes out.
   The links in these emails sign the candidate straight in (they never created an account), valid for `HRM_CANDIDATE_LINK_DAYS`.
4. **Decision boxes.** **In progress**, **Selected** and **Rejected**, with counts. Each card shows the score of every phase (Resume, Mock test %, Interview). Rejected cards show the phase they stopped at and the main reason (missing skills, weak test topics or interview areas). The rejection email contains the same reason.
5. **Send to Operation Heads.** Tick candidates in the Selected box, enter the Operation Heads' emails (remembered per opening) and an optional note. They receive one email with a score table and every resume attached; the cards show when and to whom they were sent.
6. **Onboarding** then continues from the onboarding list (see `ONBOARDING.md`).

## 9. Calibration of the pass marks (HR → Calibration)

`services/calibration.py`. The defaults (resume 75, test 70%, interview 75) are starting points, not facts about Kairoz.

1. Choose an opening and **upload 30–50 resumes of past applicants** for that kind of role. Mark each one **Good hire** (hired and did well, or would have been hired) or **Not suitable**. Each resume is scored exactly as a new applicant would be.
2. Candidates who went through this portal and got a **human** decision (selected/hired = good, "not selected" by HR = not suitable) are added automatically, with their resume, test and interview scores. Machine rejections are left out, because they would only teach the scorer to agree with itself.
3. For each stage the page shows how well the score separates the two groups (**AUC**: 0.5 is a coin toss, 0.7+ is useful, 1.0 is perfect), where every good hire and unsuitable candidate falls on the 0–100 line, and for every possible mark how many good hires it keeps and how many unsuitable candidates it screens out.
4. The **suggested mark** is the highest one that still keeps at least 90% of the good hires. It needs at least 10 examples in each group.
5. An **HR administrator** applies it to this opening or to all openings. It takes effect from the next decision; candidates already decided are not changed. Every change is in the audit log and can be reset to the default.

`python -m hr_management ats-benchmark` checks the scoring engine itself against 60 built-in reference resumes (10 role families × 6 quality levels).

## Emails sent by the agent

| Outcome | Email kind |
|---|---|
| ATS pass / fail | `test_invite` / `ats_rejection` |
| Test pass / fail | `interview_invite` / `test_rejection` |
| Interview pass (auto) / pass (manual) / sent to HR review / rejected after review | `selected` / `interview_thanks` / `interview_received` / `interview_rejection` |
| HR decision | `selected` / `not_selected` |
| Onboarding submitted | `welcome_credentials` |
| Resume drive: cleared every round | `drive_selected` |
| Resume drive: handed to Operation Heads | `ops_handover` (resumes attached) |
| Onboarding list: started / document to upload again / forms complete | `onboarding_invite` / `onboarding_reupload` / `onboarding_received` |
| Background verification request to an agency | `bgv_request` (documents attached) |
| Employee created from the onboarding list | `welcome_credentials` |

Every email is logged in **HR → Email log** and on the candidate's timeline.
