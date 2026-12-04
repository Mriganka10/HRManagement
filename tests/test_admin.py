"""Admin portal: role separation, payroll and compliance access, staff accounts, credential
email results, announcements, policy acknowledgements and helpdesk desks."""
from __future__ import annotations

import smtplib
from datetime import date, timedelta

from fastapi.testclient import TestClient

from hr_management import db, notifications
from hr_management.services import accounts, compliance, people

from conftest import HR_PASSWORD, staff_client


def _employee(hr_client, name, email, **extra):
    r = hr_client.post("/api/hr/employees", json={"full_name": name, "email": email, "designation": "Engineer",
                                                  "department": "Engineering", **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _login_new(app, emp_id):
    emp = db.fetch_one("SELECT * FROM employees WHERE id = ?", (emp_id,))
    password = accounts.reset_password(emp["account_id"], actor={"user_id": "t", "role": "admin"})
    return staff_client(app, emp["employee_code"], password, change_to="Brand-New-Pass-42")


def test_admin_user_ids_home_and_role_separation(app, hr_client, admin_client):
    me = admin_client.get("/api/auth/me").json()
    assert me["user_id"].startswith("KZA") and me["home"] == "/admin"
    assert admin_client.get("/admin", follow_redirects=False).status_code == 200
    assert hr_client.get("/admin", follow_redirects=False).headers["location"] == "/hr"
    assert admin_client.get("/hr", follow_redirects=False).headers["location"] == "/admin"
    for path in ("/api/admin/dashboard", "/api/admin/payroll", "/api/admin/compliance", "/api/admin/accounts",
                 "/api/admin/emails", "/api/admin/audit", "/api/admin/legal-documents"):
        assert hr_client.get(path).status_code == 403, path
        assert admin_client.get(path).status_code == 200, path
    # Payroll and staff accounts are no longer on the HR API.
    assert hr_client.get("/api/hr/payroll").status_code == 404
    assert hr_client.get("/api/hr/accounts").status_code in (404, 405)
    assert hr_client.get("/api/hr/audit").status_code == 404
    assert admin_client.get("/api/hr/employees").status_code == 403


def test_admin_creates_staff_and_hr_cannot_reset_staff(app, hr_client, admin_client):
    r = admin_client.post("/api/admin/accounts", json={"full_name": "Harsh HR", "email": "harsh@company.co.in", "role": "hr"}).json()
    assert r["account"]["user_id"].startswith("KZH") and r["email"]["sent"] is True
    r = admin_client.post("/api/admin/accounts", json={"full_name": "Second Admin", "email": "ops@company.co.in", "role": "admin"}).json()
    assert r["account"]["user_id"].startswith("KZA")
    hr_account = db.fetch_one("SELECT id FROM accounts WHERE email = 'harsh@company.co.in'")
    assert hr_client.post(f"/api/hr/accounts/{hr_account['id']}/reset-password").status_code == 403
    assert admin_client.post(f"/api/admin/accounts/{hr_account['id']}/reset-password").json()["ok"] is True


def test_company_domain_gets_credentials_and_failures_are_reported(app, hr_client, monkeypatch):
    # A company address (not gmail) is emailed like any other.
    r = _employee(hr_client, "Ravi Kumar", "ravi.kumar@companyname.com")
    assert r["email"]["sent"] is True and "Credentials emailed to ravi.kumar@companyname.com" in r["message"]
    log = db.fetch_one("SELECT * FROM email_log WHERE recipient = 'ravi.kumar@companyname.com' AND kind = 'welcome_credentials'")
    assert log["status"] == "sent"

    # When the mail server refuses the address, HR is told why and can resend.
    def refuse(_email):
        raise smtplib.SMTPRecipientsRefused({"neha@companyname.com": (550, b"5.7.1 Recipient rejected by policy")})
    monkeypatch.setattr(notifications, "_send_console", refuse)
    r = _employee(hr_client, "Neha Shah", "neha@companyname.com")
    assert r["email"]["sent"] is False and "Recipient rejected by policy" in r["message"]
    monkeypatch.undo()
    again = hr_client.post(f"/api/hr/employees/{r['employee']['id']}/resend-credentials").json()
    assert again["email"]["sent"] is True


def test_outgoing_mail_has_date_and_message_id():
    message = notifications._mime(notifications.Email(kind="t", to="a@companyname.com", subject="Hi", html="<p>Hi</p>", text="Hi"))
    assert message["Date"] and message["Message-ID"] and message["Message-ID"].startswith("<")


def test_admin_email_test(admin_client):
    r = admin_client.post("/api/admin/emails/test", json={"to": "it@companyname.com"}).json()
    assert r["sent"] is True and r["to"] == "it@companyname.com"
    assert admin_client.post("/api/admin/emails/test", json={"to": "nope"}).status_code == 400


def test_compliance_calendar_registers_and_documents(app, hr_client, admin_client):
    fy = compliance.financial_year()
    first = admin_client.post("/api/admin/compliance/generate", json={}).json()
    assert first["added"] == 12 * 4 + 4 + 1
    assert admin_client.post("/api/admin/compliance/generate", json={}).json()["added"] == 0  # idempotent
    items = admin_client.get("/api/admin/compliance").json()["items"]
    pf = next(i for i in items if i["category"] == "PF" and i["period"] == f"{fy}-04")
    assert pf["due_date"] == f"{fy}-05-15"
    march_tds = next(i for i in items if i["category"] == "TDS deposit" and i["period"] == f"{fy + 1}-03")
    assert march_tds["due_date"] == f"{fy + 1}-04-30"
    done = admin_client.patch(f"/api/admin/compliance/{pf['id']}", json={"status": "filed", "reference": "TRRN123"}).json()["item"]
    assert done["status"] == "filed" and done["reference"] == "TRRN123"

    emp = _employee(hr_client, "Payal P", "payal@kairoz.test", annual_ctc=600000, date_of_joining="2025-01-06")
    last = date.today().replace(day=1) - timedelta(days=1)
    period = f"{last.year}-{last.month:02d}"
    admin_client.post("/api/admin/payroll/run", json={"period": period})
    csv_text = admin_client.get(f"/api/admin/registers/pf?period={period}").text
    assert "Employee PF 12%" in csv_text and emp["employee"]["employee_code"] in csv_text
    assert admin_client.get("/api/admin/registers/pf?period=1999-01").status_code == 404

    soon = (date.today() + timedelta(days=20)).isoformat()
    r = admin_client.post("/api/admin/legal-documents", data={"title": "Trade licence", "kind": "Licence", "expires_on": soon},
                          files={"file": ("licence.pdf", b"%PDF-1.4 test", "application/pdf")}).json()
    assert r["document"]["file_name"] == "licence.pdf"
    docs = admin_client.get("/api/admin/legal-documents").json()["documents"]
    assert docs[0]["expiry_state"] == "expiring"
    assert admin_client.get(f"/api/admin/legal-documents/{docs[0]['id']}/file").content.startswith(b"%PDF")
    assert admin_client.get("/api/admin/dashboard").json()["compliance"]["expiring"]


def test_announcements_policy_acks_helpdesk_and_home(app, hr_client):
    emp = _employee(hr_client, "Kiran K", "kiran@kairoz.test")
    client = _login_new(app, emp["employee"]["id"])
    assert hr_client.post("/api/hr/announcements", json={"title": "Office closed Friday", "body": "Diwali.", "pinned": True}).status_code == 200
    home = client.get("/api/me/home").json()
    assert home["announcements"][0]["title"] == "Office closed Friday"
    assert 0 <= home["completion"]["percent"] < 100 and home["completion"]["missing"]
    to_ack = home["policies_to_acknowledge"]
    assert to_ack
    client.post(f"/api/me/policies/{to_ack[0]['id']}/acknowledge")
    assert len(client.get("/api/me/home").json()["policies_to_acknowledge"]) == len(to_ack) - 1
    summary = hr_client.get("/api/hr/policies").json()["acknowledgements"]
    assert any(p["acknowledged"] == 1 for p in summary)

    r = client.post("/api/me/requests", data={"kind": "ticket", "subject": "Laptop is slow", "category": "IT: Laptop & hardware"})
    assert r.status_code == 200, r.text
    it = hr_client.get("/api/hr/requests?desk=IT").json()
    assert [x["subject"] for x in it["requests"]] == ["Laptop is slow"] and it["desk_counts"]["IT"] == 1
    assert hr_client.get("/api/hr/requests?desk=HR").json()["requests"] == []
    assert client.get("/api/me/org").json()["people"]


def test_timesheet_submit_manager_approval_and_hr_queue(app, hr_client):
    from datetime import date as _date

    from hr_management.services import timesheets

    boss = _employee(hr_client, "Mona Manager", "mona@kairoz.test")
    worker = _employee(hr_client, "Wasim Worker", "wasim@kairoz.test", manager_id=boss["employee"]["id"])
    wc, bc = _login_new(app, worker["employee"]["id"]), _login_new(app, boss["employee"]["id"])
    week = timesheets.week_start().isoformat()
    sheet = wc.get(f"/api/me/timesheets?week={week}").json()
    assert sheet["timesheet"]["status"] == "new" and len(sheet["days"]) == 7
    rows = [{"project": "Smart Lock", "task": "Face API", "hours": [8, 8, 7.5, 0, 0, 0, 0]}, {"project": "", "task": "", "hours": []}]
    draft = wc.put(f"/api/me/timesheets/{week}", json={"entries": rows}).json()["timesheet"]
    assert draft["status"] == "draft" and draft["total_hours"] == 23.5 and len(draft["entries"]) == 1
    assert wc.put(f"/api/me/timesheets/{week}", json={"entries": [{"project": "X", "hours": [25]}]}).status_code == 400
    sub = wc.put(f"/api/me/timesheets/{week}", json={"entries": rows, "submit": True}).json()["timesheet"]
    assert sub["status"] == "submitted"
    assert wc.put(f"/api/me/timesheets/{week}", json={"entries": rows}).status_code == 409
    team = bc.get("/api/me/team").json()
    assert [t["id"] for t in team["timesheets"]] == [sub["id"]]
    assert hr_client.get("/api/hr/timesheets").json()["timesheets"][0]["id"] == sub["id"]
    assert bc.post(f"/api/me/team/timesheets/{sub['id']}/decision", json={"approve": False}).status_code == 400
    back = bc.post(f"/api/me/team/timesheets/{sub['id']}/decision", json={"approve": False, "comment": "Split the task"}).json()["timesheet"]
    assert back["status"] == "rejected"
    wc.put(f"/api/me/timesheets/{week}", json={"entries": rows, "submit": True})
    ok = hr_client.post(f"/api/hr/timesheets/{sub['id']}/decision", json={"approve": True}).json()["timesheet"]
    assert ok["status"] == "approved"
    home = wc.get("/api/me/home").json()
    assert home["timesheet"]["status"] == "approved" and home["timesheet"]["per_day"][0] == 8


def test_remember_me_controls_cookie_lifetime(app, hr_client):
    emp = _employee(hr_client, "Rina R", "rina@kairoz.test")
    row = db.fetch_one("SELECT * FROM employees WHERE id = ?", (emp["employee"]["id"],))
    password = accounts.reset_password(row["account_id"], actor={"user_id": "t", "role": "admin"})
    client = TestClient(app)
    r = client.post("/api/auth/login", json={"user_id": row["employee_code"], "password": password, "remember": False})
    assert "Max-Age" not in r.headers["set-cookie"].split("hrm_session=")[1].split(",")[0]
    r = client.post("/api/auth/login", json={"user_id": row["employee_code"], "password": password})
    assert "Max-Age" in r.headers["set-cookie"]
