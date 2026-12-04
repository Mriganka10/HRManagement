# HR portal (`/hr`)

HR staff sign in with a **`KZH####` user ID and password** (roles `hr_admin` and `hr`; both see the same HR
portal). Payroll, Legal & Compliance, staff accounts, the email log and the audit log are in the separate
**Admin portal** (`/admin`, `KZA####` user IDs): see [ADMIN_PORTAL.md](ADMIN_PORTAL.md).

The sidebar: **Dashboard**, **Approvals**, and menus **Hiring** (Pipeline, Job openings, Onboarding, Benchmarking,
Calibration), **People** (Employees, Org view, Performance, Talent & skills), **Time & leave** (Leave, Attendance,
**Timesheets**) and **Workplace** (Helpdesk, Announcements, Policies). The search box also finds employees by name or ID.

* **Timesheets** lists weekly timesheets (Waiting / Approved / Sent back / All). HR can approve or send back any sheet;
  normally the reporting manager does it from **My team** in the employee portal. Sheets of employees without a
  manager come to HR. Waiting sheets also appear under **Approvals**.

* **Approvals** lists everything waiting on HR in one place: leave, open helpdesk tickets, face check-in setups,
  candidates to decide, onboarding and check-ins due.
* **Helpdesk** (was Service desk) groups tickets by desk: HR, IT, Finance & Payroll, Admin. Employees choose the desk
  and topic when they raise a ticket; reimbursements go to Finance & Payroll.
* **Announcements**: post a notice (optionally pinned, with an end date). Every employee is notified and the latest
  shows as a banner on their home page.
* **Policies** shows how many employees acknowledged the current version of each policy. Editing a policy asks
  everyone to acknowledge it again.
* **Employees → Job & access → Resend credentials** emails a new temporary password and the welcome email again.
  When the first credentials email fails, HR sees the reason immediately.

The sidebar badges show work that needs attention: candidates awaiting a decision, onboarding forms pending (and onboarding-list candidates whose documents need checking or whose BGV is cleared), leave waiting on HR, open requests, and reviews due.

**Attendance** shows Present, Late, **Planned Leave** (approved leave), **Unplanned Leave** (a missed working day taken from Casual, then Earned Leave) and **LWP** (a missed day with no balance left, cut from salary). **Service desk** shows the bill (PDF) on every reimbursement.

## Overview

**Dashboard** shows:
* headcount (probation, notice, joined in the last 30 days, by department) and 12-month attrition
* today's check-ins and late arrivals
* pending leave and HR requests, candidates awaiting a decision, onboarding forms pending
* the hiring funnel and open roles (applicants and hired against openings)
* who is on leave today
* probation ends, birthdays and work anniversaries in the next 30 days
* recent hires

## Recruitment

| Section | Purpose |
|---|---|
| **Hiring pipeline** | Board columns: resume screen, mock test, interview, decision (including **Interview under HR review**), selected and hired. Filter by role or search. A candidate card opens a drawer with the decision panel (Select / Not selected, or **Clear interview / Reject** for an interview under review with the reasons it was flagged), competency scorecard, evidence-based SWOT, integrity and **camera-monitoring** events, ATS breakdown, test topic results, and every interview answer with the **model key points it made or missed**, the AI judge's reasons and factual errors, and the **hidden-test results** of each coding answer; emails sent, timeline and resume download |
| **Job openings** | Create and edit openings (title, department, location, minimum years, CTC, openings, required skills, description), and open or close them |
| **Benchmarking** | Rank all candidates for one role on the same criteria, with each competency compared to the role average |
| **Calibration** | Upload 30–50 past applicants per opening and mark each Good hire / Not suitable; see how well each score separates them (AUC), every possible pass mark's effect, and a suggested mark. HR administrators apply it to one opening or all. See RECRUITMENT.md §9 |
| **Hiring pipeline → Resume drive & screening** | Per opening: upload resumes (or sync the SharePoint folder), **Initiate screening**, and watch the **In progress / Selected / Rejected** boxes fill with each phase's score and the rejection reason; **Send to Operation Heads** with resumes attached. See RECRUITMENT.md §8 |
| **Onboarding** | **Onboarding list**: add candidates from Selected or manually, **Initiate onboarding**, follow each candidate's progress, verify or reject documents, send for background verification, record the result and **Create employee**. **Careers-portal forms**: the original tracker. See ONBOARDING.md |

## People

| Section | Purpose |
|---|---|
| **Employees** | Directory with search and department/status filters. **Add employee** for existing staff. The profile has seven tabs: **Overview** (personal, bank, skills, skill gap, education, experience), **Job & access** (designation, department, reporting manager, status, joining/probation/exit dates, location; reset password or deactivate the account; direct reports), **Leave** (balances, history, approve/reject, attendance calendar), **Payroll** (CTC, monthly TDS, payslips), **Requests**, **Performance** (reviews, add review), **Documents** (generate certificates and letters) |
| **Leave** | The approval queue for all leave. Requests without a manager wait here; HR can decide any request. Edit leave types (quota, notice, maximum consecutive days, paid, half days, probation). Manage holidays |
| **Attendance** | **Day view**: status, check-in and check-out, how they checked in (face with match score, fingerprint with device), where (map link, or the place they typed) and the check-in photo. **Check-in setup**: approve or reject face set-ups (3 photos), reset a face, remove fingerprint devices. See [CHECK_IN.md](CHECK_IN.md) |
| **Payroll** | Run payroll for a month: every active employee, pro-rated for joining date and unpaid leave, with PF, PT and TDS. Payslip list with totals. Salary structures (click through to edit CTC/TDS) |
| **Service desk** | Every employee request in one queue. Filter by status and type. Open a request to reply, mark it in progress, or approve/resolve or reject. Approving has effects: an attendance correction updates attendance, a document request generates the document, a resignation moves the employee to notice with an exit date |
| **Policies** | Write and edit company policies (one rule per line works best). Employees read them and the AI assistant answers from them |

## Intelligence

| Section | Purpose |
|---|---|
| **Talent & skills** | **Find people inside Kairoz first**: search employees by required skills (or an opening's skills). Results are split into *ready now* and *could be ready with training*, with training suggestions. Also shows the company-wide skill map and skills by department |
| **Performance** | Check-ins due at 3/6/12 months. **Recruitment intelligence**: how each recruitment signal correlates with later performance ratings |

## Admin

| Section | Purpose |
|---|---|
| **Access & accounts** | Every account (HR and employees): role, status (active, temporary password, locked, deactivated), last sign-in. Add HR users (emails a `KZH` ID), reset passwords (emails a temporary one and signs the user out everywhere), deactivate or reactivate |
| **Email log** | Every email the system sent, with delivery status and errors |
| **Audit log** | Sign-ins, profile views (which expose PAN and bank details), salary changes, approvals, account changes, onboarding |
