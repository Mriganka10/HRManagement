# Admin portal (`/admin`)

Administrators sign in at `/login` with a **`KZA####` user ID** and password. HR (`KZH####`) cannot open this
portal and administrators do not see the HR portal. Create the first administrator with
`python -m hr_management create-admin --email admin@kairoz.com --name "Admin"` or the `HRM_BOOTSTRAP_ADMIN_*`
settings; further administrators and HR accounts are added in **Staff accounts**.

| Section | What it does |
|---|---|
| **Dashboard** | Last payroll run, statutory items overdue or due this week, legal documents expired or expiring in 60 days, employees without a salary structure, failed emails in the last 7 days, locked accounts |
| **Run payroll** | Generate payslips for a month (pro-rated for joining date and unpaid leave, with PF, professional tax and TDS) and open any payslip. See PAYROLL.md |
| **Salary structures** | Every employee's CTC and monthly TDS; open one to change it and see the history and payslips |
| **Statutory calendar** | One click creates the year's items for the Indian financial year (April–March): PF and ESI by the 15th, Professional Tax by the 21st, TDS on salary by the 7th (30 April for March), TDS returns 24Q (31 Jul, 31 Oct, 31 Jan, 31 May) and Form 16 (15 June). Mark items filed with the date and challan/reference number, edit due dates (PT dates differ by state), mark items not applicable (e.g. ESI when not covered) or add your own |
| **Registers** | CSV downloads for a month, built from its payslips: salary register, Provident Fund register (employee and employer 12% on EPF wages up to ₹15,000), Professional Tax register, TDS on salary register |
| **Legal documents** | Contracts, NDAs, licences, registrations, certificates, insurance and leases with the other party, issue and expiry dates and the file (PDF, Word, PNG, JPG up to 15 MB). Expired and expiring-in-60-days documents are flagged |
| **Policy acknowledgements** | For each policy, how many active employees acknowledged its current version |
| **Staff accounts** | Add HR (`KZH…`), HR administrator (`KZH…`) or Admin (`KZA…`) accounts; reset passwords and deactivate any account. The result of the credentials email is shown straight away |
| **Email log** | Every email with its status and error. **Send test email** checks delivery to one address and shows the exact SMTP/SES error |
| **Audit log** | Who did what, searchable by user ID, action or record |

API: everything is under `/api/admin/*` and requires the `admin` role (see API.md).
