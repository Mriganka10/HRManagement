# Employee portal (`/me`)

Employees sign in with their **user ID (`KZE####`) and password** at `/login?as=employee`. **Remember me** keeps them signed in after the browser closes (up to the session lifetime); untick it on shared computers.

The frame is the same in all three portals: a dark sidebar with the user's name and role, menus that open into sub-items (e.g. **Time → Attendance, Timesheet**), Help & support and Sign out at the bottom; a top bar with search (pages, and in HR also employees by name or ID; press `/`), today's date, language, notifications with an unread count, and a user menu (My profile, Change password, Notifications, Help & support, Sign out). HR staff who also have an employee record see a link to their own employee portal.

* **Show / hide password**: the eye button on every password field shows what was typed (useful for the temporary password from HR's email).
* **Forgot password?**: under the sign-in button. Enter the user ID, get a 6-digit code by email, and choose a new password; no HR ticket needed. HR can still reset an employee's password (or **Resend credentials**) from the employee's page.
* On a phone the teal panel is a short strip with the logo and heading, so the form is on the first screen. Missing fields are shown in red under the field itself.

| Section | What employees can do |
|---|---|
| **Dashboard** | Welcome banner with the live clock and Check in / Check out (camera or fingerprint, see [CHECK_IN.md](CHECK_IN.md)); quick tiles (Apply leave, Fill timesheet, Raise a request, View payslip); cards: attendance overview (donut of present days this month), leave balance, recent announcements, your requests, this week's timesheet (hours per day), quick links, a to-do list (team approvals, timesheet, policies to acknowledge, profile completion) and what is coming up (payslip, holidays, probation end). Type a question in the search box and pick **Ask Kairoz** to send it to the assistant |
| **Timesheet** (Time → Timesheet) | One sheet per week: rows of project and task with hours for each day, totals per day and week, and the attendance hours (check-in to check-out) for the same days as a reference. **Save draft** or **Submit for approval**; it goes to the reporting manager (HR when there is none). A sheet that is sent back shows the reason and can be edited and submitted again. Past weeks are listed under **Recent weeks** |
| **Ask Kairoz** | The HR assistant: ask in plain language; it acts on their behalf after they confirm (below) |
| **Helpdesk** | Raise a ticket to the **HR, IT, Finance & Payroll or Admin** desk (desk and topic in one list), claims, document requests, attendance corrections and resignation; follow Open / In progress / Resolved |
| **Policies** | Read each policy and press **I have read this**; edited policies ask again |
| **Announcements** | Everything HR has posted |
| **Org view** | The reporting tree of the company, with the employee highlighted |
| **Leave** | Balances per type; apply with a **live eligibility check** (working days, notice, maximum days, probation, overlap, balance); history; cancel future leave |
| **Attendance** | Monthly calendar (present, late, half day, **Planned Leave**, **Unplanned Leave**, **LWP**, holiday) with check-in and check-out times; request a correction. A working day with no check-in and no approved leave becomes Unplanned Leave, deducted from Casual Leave, then Earned Leave; when both are empty it is LWP and cut from salary. A correction or leave approved for that day gives it back |
| **Payslips** | Salary structure, monthly payslips with each deduction explained in plain language, printable payslip (Save as PDF) |
| **HR requests** | Raise tickets, reimbursement claims (**the bill must be attached as a PDF** – no bill, no request), document requests, attendance corrections and resignations; talk to HR on each request; track status |
| **Profile** | Employment details (ID, designation, department, manager, joining date, probation); edit phone, address, emergency contact, LinkedIn and **skills**; PAN and bank details masked until "Show full details" |
| **Documents** | Employment, salary and address-proof certificates and experience letters issued by HR; printable |
| **Growth** | Skill coverage for their role with missing skills and training suggestions, **internal job matches**, performance check-ins |
| **Policies** | Every company policy |
| **My team** (managers only) | Approve or reject leave from direct reports, see who is in today, record 3/6/12-month check-ins |
| **Notifications** | Bell icon: leave decisions, payslips, HR replies, new team members |

## The context-aware AI assistant

`services/assistant.py`. The assistant knows the employee's designation, department, tenure, reporting manager, employment and probation status, leave balances, pending leave, open requests and latest payslip. That makes its answers specific to the person rather than generic.

### What it can do

| Ask | Tool | Changes data? |
|---|---|---|
| "How many leaves do I have left?" | `leave_balance` | no |
| "Casual leave next Monday", "sick leave today", "WFH from 12 Dec for 2 days", "half day on Friday" | `check_leave`, then the **Apply** button | yes, after confirmation |
| "Status of my leave" | `my_leave` | no |
| "Explain my last payslip", "why is my salary lower in October?", "what is PF?" | `payslip` + explanation | no |
| "What is the notice period?", "can I carry forward earned leave?" | `policy` (answers from the policy text) | no |
| "Raise a ticket: my laptop VPN is not working" | `raise_ticket` | yes, after confirmation |
| "Reimburse ₹1,200 for travel to the client" | `reimbursement` | yes, after confirmation |
| "I need an employment certificate" | `request_document` | yes, after confirmation |
| "I forgot to check in yesterday, came at 9:40" | `attendance_correction` | yes, after confirmation |
| "Status of my requests" | `track_requests` | no |
| "Who is my manager?", "when does my probation end?" | `my_profile` | no |
| "Upcoming holidays", "my attendance this month" | `holidays`, `attendance_summary` | no |
| "I want to resign" | `resign` (proposes a last working day from the notice period) | yes, after confirmation |

### How it works: plan → act → confirm

1. **Plan.** Exactly one tool is chosen for each message.
   - With `HRM_LLM_API_KEY` (or `HRM_ASSISTANT_LLM_API_KEY`) set, an LLM plans using a strict JSON schema. It receives the employee context, the last few turns and the message, all wrapped as untrusted data blocks, which guards against prompt injection.
   - Without a key, or if the LLM fails, a rule-based planner with a date parser does the same job. It understands "today", "tomorrow", "next Monday", "15 Dec", "12/12", "for 3 days", "half day" and similar phrases.
2. **Act.** Read-only tools run immediately. Write tools return a **proposed action** with a button.
3. **Confirm.** The employee clicks it. `execute` calls the same services as the UI, which re-check eligibility, balances and permissions. Nothing changes without the click.

Policy answers quote the matching policy passage. If the question is about something the policies never mention (for example "maternity leave" when no such policy exists), the assistant does **not** guess. It offers to raise an HR ticket instead.

**Arabic**: the assistant understands requests written in Arabic (dates, leave types, payslips, policies, tickets, documents, attendance corrections) and replies in Arabic when the portal is in Arabic — with or without an LLM. See [LANGUAGES.md](LANGUAGES.md). Multilingual *voice* for frontline workforces is on the roadmap.
