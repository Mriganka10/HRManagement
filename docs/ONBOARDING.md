# Onboarding: from selected candidate to employee

There are two ways in. Both end with the same employee record, account and salary structure.

* **Onboarding list** (HR-led, `services/onboarding_cases.py`): for candidates from the Resume drive, or anyone HR adds. Profile → documents → KYC → document checks → background verification → employee. Described first.
* **Careers-portal form** (`services/onboarding.py`): candidates who applied themselves and were selected fill one form; the employee is created when they submit. Unchanged; described further down.

## Onboarding list

**HR → Onboarding → Onboarding list.**

1. **Build the list.** **Add from Selected** lists candidates who cleared every round and are not on the list yet. **Add manually** takes a name, email, opening and the resume.
2. **Initiate onboarding** (one or many). For each candidate the tool:
   * creates the **profile from the resume**: name, surname, phone, education, skills, experience, certifications;
   * creates a temporary **onboarding user ID** (`KZO####`) and password, valid only for the onboarding portal;
   * emails them with a link to `/onboarding/login`.
   The offer (designation, department, location, type, CTC, joining date) is taken from the opening; HR can edit it at any time.
3. **Candidate, step 1 – profile.** They check the profile, edit anything and press **OK – my details are correct**.
4. **Candidate, step 2 – documents.** One tile per document; a tile turns green when the file is accepted. Each file is checked for type (by extension *and* content), and size:

   | Document | Format | Max size |
   |---|---|---|
   | Passport-size photo | JPG | 500 KB |
   | Aadhaar card (both sides) | PDF or JPG | 2 MB |
   | PAN card | PDF or JPG | 2 MB |
   | Bank account details (cancelled cheque / passbook / statement) | PDF or JPG | 2 MB |
   | 10th certificate, 10th marksheet | PDF | 2 MB each |
   | 12th certificate, 12th marksheet | PDF | 2 MB each |
   | Graduation certificate | PDF | 2 MB |
   | Graduation marksheets (all in one PDF) | PDF | 5 MB |
   | Employment certificate (experience / relieving letter) | PDF | 5 MB – required when the profile or KYC shows work experience |

   **Submit documents** unlocks when every required tile is green.
5. **Candidate, step 3 – KYC form.** Personal (date of birth, gender, blood group, marital status, father's/guardian's name, nationality, current and permanent address, PIN, emergency contact), identity and bank (Aadhaar, PAN, bank name, holder, account number, IFSC) and professional (experience, last employer and designation, notice period, UAN, LinkedIn), plus a declaration. Formats are validated. **Only the last 4 Aadhaar digits are stored.** The onboarding is then complete; the candidate gets a confirmation email and HR a notification.
6. **HR checks the documents** in the candidate's drawer: open each one, **Verify** it, or **Reject** it with a reason. A rejection emails the candidate, who signs in again and uploads that document; the case returns to HR when they click **Send to HR**.
7. **Background verification.** When every document is verified, **Send for background verification**. With an agency email, the agency receives the candidate's details with the documents attached (up to about 9 MB; larger sets are noted as to be shared separately). Leave it empty if HR does the checks. Then record **Cleared** or **Failed** (with a note; a failed case can be sent again).
8. **Create employee** (only after BGV is cleared). HR confirms the offer; the tool creates the employee record, the employee account (`KZE####`, temporary password), the salary structure, moves a linked application to `hired`, copies the documents into the employee's **Documents**, and emails the employee credentials. The onboarding login stops working.

Statuses: `listed` → `invited` → `submitted` (↔ `reupload`) → `bgv` → `bgv_cleared` / `bgv_failed` → `hired`. HR can remove a candidate who has not started, or **withdraw** onboarding later (the login stops working).

## Careers-portal form

`services/onboarding.py`

## Flow

1. **Selection.** The interview is passed with `HRM_AUTO_SELECT=true`, or HR clicks **Select**. The application moves to `selected` and an onboarding record is created.
2. **Prefill from the resume.** The stored resume is parsed again and these fields are filled in:
   - full name and phone
   - city (as the current address)
   - LinkedIn
   - skills (canonicalised)
   - education rows (degree, institution, year, score)
   - work experience (title, company, period, highlights)
   - certifications

   The **offer** comes from the job opening: designation, department, location, employment type, CTC, and a date of joining two weeks out (next Monday).
3. **Selection email.** It contains a **Complete onboarding** link.
4. **Candidate review** in the careers portal.
   - Prefilled fields are marked **from your resume** and can be edited. Education and experience rows can be added or removed.
   - The candidate adds date of birth, gender, blood group, emergency contact, PAN and bank details.
   - **Save draft** keeps the work in progress.
5. **Validation**:
   - required fields are present
   - phone numbers have 10 or more digits
   - age is between 18 and 70
   - PAN format `ABCDE1234F`
   - IFSC format `ABCD0XXXXXX`
   - account number is 9–18 digits
   - at least one skill
   - the accuracy declaration is ticked
6. **Submission**, as one guarded operation: the record is claimed `pending → processing` so a double click cannot create two employees. Then:
   - the **employee record** is created with Employee ID `KZE####`, `probation` status and `probation_end` set to joining date + `HRM_PROBATION_MONTHS`;
   - the **employee account** is created with user ID = Employee ID and a random 12-character temporary password (`must_change_password`);
   - the **salary structure** is created from the offer CTC;
   - the application moves to `hired`;
   - the **welcome email** carries the user ID and temporary password;
   - HR gets an in-app notification.
7. **First sign-in.** At `/login` the employee must set their own password. Changing it signs out every other session. Their employee portal is then fully set up: leave balances pro-rated from the joining date, policies, the assistant and their profile.

If anything fails during step 6, the record goes back to `pending` and the candidate can submit again.

## HR view

* **HR → Onboarding → Careers-portal forms** lists every candidate selected in the careers portal: waiting or completed, with the Employee ID and joining date.
* The employee then appears in **HR → Employees**. HR assigns the reporting manager, adjusts designation, department or joining date, sets monthly TDS and generates documents.

## Adding existing staff

**HR → Employees → Add employee** creates the employee record, account and salary structure directly, and emails the credentials. Use it for people who joined before the portal existed.
