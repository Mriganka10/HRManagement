"""Announcements: HR posts short notices; employees see the latest on their home page.

A pinned announcement stays at the top until it is unpinned or expires. Every active
employee gets an in-app notification when one is posted.
"""
from __future__ import annotations

from datetime import date

from .. import db, notifications
from . import ServiceError

CATEGORIES = ["General", "Policy", "Event", "Holiday", "IT", "Payroll"]


def active(limit: int = 10) -> list[dict]:
    today = date.today().isoformat()
    return db.fetch_all(
        "SELECT * FROM announcements WHERE expires_on IS NULL OR expires_on = '' OR expires_on >= ? "
        "ORDER BY pinned DESC, id DESC LIMIT ?", (today, limit))


def all_items(limit: int = 100) -> list[dict]:
    return db.fetch_all("SELECT * FROM announcements ORDER BY pinned DESC, id DESC LIMIT ?", (limit,))


def post(data: dict, *, actor: dict) -> dict:
    title = str(data.get("title") or "").strip()[:150]
    body = str(data.get("body") or "").strip()[:4000]
    if len(title) < 3:
        raise ServiceError("Add a title.")
    expires = str(data.get("expires_on") or "").strip()
    if expires:
        try:
            expires = date.fromisoformat(expires).isoformat()
        except ValueError as exc:
            raise ServiceError("Choose a valid end date.") from exc
    category = data.get("category") if data.get("category") in CATEGORIES else "General"
    item_id = db.insert("announcements", {"title": title, "body": body, "category": category,
                                          "pinned": int(bool(data.get("pinned"))), "expires_on": expires or None,
                                          "posted_by": actor["full_name"], "created_at": db.now_iso()})
    for row in db.fetch_all("SELECT id FROM accounts WHERE role = 'employee' AND is_active = 1"):
        notifications.notify(row["id"], title, body[:200], "/me#/")
    db.audit(actor["user_id"], "announcement_posted", "announcement", item_id)
    return db.fetch_one("SELECT * FROM announcements WHERE id = ?", (item_id,))  # type: ignore[return-value]


def set_pinned(item_id: int, pinned: bool, *, actor: dict) -> None:
    if not db.update("announcements", item_id, {"pinned": int(pinned)}):
        raise ServiceError("Announcement not found.", 404)
    db.audit(actor["user_id"], "announcement_pinned" if pinned else "announcement_unpinned", "announcement", item_id)


def delete(item_id: int, *, actor: dict) -> None:
    db.execute("DELETE FROM announcements WHERE id = ?", (item_id,))
    db.audit(actor["user_id"], "announcement_deleted", "announcement", item_id)
