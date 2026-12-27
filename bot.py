"""Appeal Desk — private, English, GAC-only Telegram bot."""

import asyncio
import datetime as dt
import html
import io
import json
import os
import re
import time
import zipfile
from pathlib import Path

import httpx

from appeal import (
    FIELDS,
    GAC,
    KINDS,
    PROFILE,
    Problem,
    drafts,
    edit,
    missing,
    prepare,
    username,
    when,
)
from documents import build
from storage import DB
from tracking import CONFIG, Instagram, file_case, recovered, report, update

HOME = Path(__file__).resolve().parent
HELP = """Appeal Desk  /  Instagram • GAC India

1. Send @username to create or resume a private case.
2. Send the Meta receipt, original complaint, reply and Instagram notice as photos or image files. Albums work. Use /images to check where each page goes.
3. Check the extracted details. Use /edit for missing dates. Use /build for the PDFs and browser file or /text for English drafts.
4. Open /helper, then sign in to GAC yourself. Check the fields and files before you submit.
5. Use /filed after submission to start tracking. Tap Confirm access only after testing the account.

Use /cases to switch accounts, /status to check progress and /delete to erase a case. Never send a password, CAPTCHA or OTP. Use only evidence you are authorized to handle."""
EDIT = """Send one or more lines. Replace the examples with verified details. Dates are day/month/year or YYYY-MM-DD.

ticket S-1234567890123456
complaint 25/12/2026
reply 26/12/2026
disabled 24/12/2026
policy Account Integrity
review yes
response closed
note My own reason for requesting review.
name Account holder name

review yes means the in-app appeal was rejected and no further review is available. Response options are closed (wrong channel), upheld, other or none (no reply). Optional fields include contact, followers, ig_id and category page. Clear a field using a dash, e.g. note -

Only enter a real date for each message. In Gmail, expand the details beside “to me”. A disabled date is a separate event."""
GUIDE = """Use the helper on the official English GAC form in your own browser.

Desktop Chrome or Edge • Extract the browser ZIP and load the folder as an unpacked extension.
iPhone • Install a compatible Safari userscript manager, then add the .user.js file and allow it only on gac.gov.in.

Log in directly on GAC, choose the correct appellant and Instagram, then open the appeal form. In the Appeal Desk panel import the case .json from /build. Check the preview, tap Fill and attach, and verify both uploads. If a field is missed, use the panel's copy or download controls. You handle CAPTCHA, OTP, declarations and final submission.

After submission send /filed or record the real time with /filed 2026-12-27 14:30 #12345/2026. All times are in India."""
LABELS = {
    "complaint": "Complaint date",
    "reply": "Reply date",
    "disabled": "Disablement date",
    "ticket": "Meta number",
    "policy": "Policy",
    "review": "In-app review",
    "response": "Meta response",
    "note": "Personal context",
    "ig_id": "Instagram ID",
    "name": "Account holder",
    "followers": "Followers",
    "category": "Form category",
    "contact": "Officer contact",
}
PROMPTS = {
    "complaint": "Send the date you filed the Meta complaint. Check the acknowledgement details. Use DD/MM/YYYY.",
    "reply": "Send the date of Meta's reply to your grievance. A receipt alone is not a decision. Use DD/MM/YYYY.",
    "ticket": "Paste the Meta reference including S- from the complaint acknowledgement.",
    "disabled": "Send the disablement date printed on the Instagram notice, DD/MM/YYYY.",
    "policy": "Send the policy named in the notice, e.g. Account Integrity.",
    "note": "Send one sentence in your own words explaining the mistake. Use up to 380 characters.",
    "response": "Send closed, upheld, other or none. Use closed if Meta declined to help through that channel.",
    "review": "Send yes only if the in-app appeal was rejected with no further option, otherwise no or unknown.",
    "mail": "Send your complaint and response screenshots. Add the caption complaint or reply if necessary.",
}


def action(label, op, cid=""):
    return {"text": label, "callback_data": op + (":" + cid if cid else "")}


def link(label, url):
    return {"text": label, "url": url}


def kb(*rows):
    return {"inline_keyboard": [list(row) for row in rows if row]}


def clean(s):
    return html.escape(str(s))


def as_code(s):
    return "<pre>" + clean(s) + "</pre>"


def start_rows():
    return kb(
        [action("My cases", "list"), action("How it works", "help")],
        [link("GAC portal", GAC), action("Form helper", "helper")],
    )


class ApiError(Exception):
    pass


class Telegram:
    def __init__(self, client, token):
        self.net = client
        if not re.fullmatch(r"\d{4,}:[\w-]{20,}", token):
            raise SystemExit("Set a valid BOT_TOKEN as a platform secret.")
        self.base = "https://api.telegram.org/bot" + token + "/"
        self.file = "https://api.telegram.org/file/bot" + token + "/"
        self.last = {}
        self.locks = {}

    async def call(self, method, files=None, **payload):
        chat = payload.get("chat_id")
        if chat is not None:
            async with self.locks.setdefault(chat, asyncio.Lock()):
                await asyncio.sleep(
                    max(0, self.last.get(chat, 0) + 1.02 - time.monotonic())
                )
                self.last[chat] = time.monotonic()
        for _ in range(3):
            if files:
                data = {
                    k: json.dumps(v) if isinstance(v, (dict, list, bool)) else str(v)
                    for k, v in payload.items()
                }
                r = await self.net.post(
                    self.base + method, data=data, files=files, timeout=65
                )
            else:
                r = await self.net.post(self.base + method, json=payload, timeout=48)
            if r.status_code == 409:
                raise ApiError("conflict")
            if r.status_code == 429:
                delay = r.json().get("parameters", {}).get("retry_after", 10)
                await asyncio.sleep(min(180, delay + 1))
                continue
            if r.status_code != 200 or not r.json().get("ok"):
                raise ApiError(str(r.status_code))
            return r.json()["result"]
        raise ApiError("rate limited")

    async def send(self, uid, text, keyboard=None, rich=False):
        payload = dict(
            chat_id=uid, text=text, link_preview_options={"is_disabled": True}
        )
        if keyboard:
            payload["reply_markup"] = keyboard
        if rich:
            payload["parse_mode"] = "HTML"
        return await self.call("sendMessage", **payload)

    async def doc(self, uid, name, b, cap):
        ct = {
            ".pdf": "application/pdf",
            ".json": "application/json",
            ".zip": "application/zip",
        }.get(Path(name).suffix, "text/plain")
        return await self.call(
            "sendDocument",
            files={"document": (name, b, ct)},
            chat_id=uid,
            caption=cap,
            protect_content=False,
        )

    async def download(self, media):
        if media.get("file_size", 0) > 10_000_000:
            raise Problem("Send a screenshot under 10 MB.")
        f = await self.call("getFile", file_id=media["file_id"])
        if f.get("file_size", 0) > 10_000_000:
            raise Problem("Send a screenshot under 10 MB.")
        path = f.get("file_path", "")
        if not re.fullmatch(r"[\w./-]+", path) or ".." in path:
            raise Problem("Unreadable Telegram attachment.")
        r = await self.net.get(self.file + path, timeout=35)
        if r.status_code != 200 or len(r.content) > 10_000_000:
            raise Problem("Download failed. Try sending the image again.")
        return r.content


class Desk:
    def __init__(self, db, tg, ig, owners, days=14):
        self.db = db
        self.tg = tg
        self.ig = ig
        self.owners = owners
        self.days = days
        self.pending = {}
        self.groups = {}
        self.compute = asyncio.Semaphore(
            max(1, min(3, int(os.getenv("OCR_WORKERS", "2"))))
        )
        self.running = set()
        self.last_daily = 0

    def controls(self, c):
        key = c["id"]
        if c["stage"] == "draft":
            rows = []
            need = missing(c, self.db.pics(c))
            if need:
                rows.append(
                    [
                        action(
                            "Add " + LABELS.get(k, "evidence").lower(), "ask_" + k, key
                        )
                        for k, _ in need[:2]
                    ]
                )
            rows.extend(
                [
                    [
                        action("Review & build", "review", key),
                        action("English text", "text", key),
                    ],
                    [
                        action("Edit details", "edit", key),
                        action("Screenshots", "images", key),
                    ],
                    [action("I've filed", "filing", key), action("My cases", "list")],
                ]
            )
            return kb(*rows)
        rows = [
            [link("Open Instagram", PROFILE.format(c["user"])), link("GAC status", GAC)]
        ]
        if c["stage"] != "recovered":
            rows.append(
                [
                    action("Check now", "check", key),
                    action("Confirm access", "confirm", key),
                ]
            )
            rows.append(
                [
                    action(
                        "Resume" if c["stage"] == "paused" else "Pause checks",
                        "toggle",
                        key,
                    ),
                    action("My cases", "list"),
                ]
            )
        else:
            rows.append([action("My cases", "list")])
        return kb(*rows)

    async def card(self, c, lead=""):
        u = c["owner"]
        if c["stage"] != "draft":
            info = report(c) + "\nCheck mode  " + self.ig.mode
        else:
            pics = self.db.pics(c)
            n = sum(p["kind"] == "notice" for p in pics)
            info = f"@{c['user']}    /    Draft\n{len(pics) - n} mail pages   •   {n} account notices"
            for k in LABELS:
                if k in c:
                    info += "\n" + LABELS[k] + "  " + str(c[k])
            need = missing(c, pics)
            info += "\n\n" + (
                "Still needed\n" + "\n".join("• " + v for _, v in need)
                if need
                else "Ready to review. Check every date and digit."
            )
            if len(pics) == 0:
                info += "\n\nSend your screenshots now. Albums are welcome."
            if not n:
                info += "\nThe second PDF will use your supporting statement unless you add a notice."
        await self.tg.send(u, (lead + "\n\n" if lead else "") + info, self.controls(c))

    async def listing(self, u, page=0):
        cases = self.db.all(u)
        if not cases:
            return await self.tg.send(
                u, "No cases yet. Send @username, then screenshots.", start_rows()
            )
        page = max(0, min((len(cases) - 1) // 10, page))
        rows = [
            [
                action(
                    "@" + c["user"] + "   ·   " + c["stage"].capitalize(),
                    "pick",
                    c["id"],
                )
            ]
            for c in cases[page * 10 : (page + 1) * 10]
        ]
        nav = []
        if page:
            nav.append(action("Previous", "list" + str(page - 1)))
        if len(cases) > (page + 1) * 10:
            nav.append(action("More", "list" + str(page + 1)))
        await self.tg.send(
            u,
            f"Your cases   /   {len(cases)}\nChoose a profile or send another @username.",
            kb(*rows, nav),
        )

    def active(self, u, cid):
        if self.db.current(u)[0] != cid:
            raise Problem("Another case is selected. Use /cases before continuing.")
        return self.db.get(u, cid)

    async def helper(self, u):
        path = HOME / "browser"
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for f in ("manifest.json", "AppealDesk.user.js"):
                bundle.write(path / f, f)
        await self.tg.send(u, GUIDE, kb([link("Open GAC", GAC)]))
        await self.tg.doc(
            u,
            "AppealDeskBrowser.zip",
            z.getvalue(),
            "For desktop Chrome or Edge. Install once.",
        )
        await self.tg.doc(
            u,
            "AppealDesk.user.js",
            (path / "AppealDesk.user.js").read_bytes(),
            "For Safari with a compatible userscript manager. Install once.",
        )

    async def review(self, c, preview=False):
        pics = self.db.pics(c)
        values = drafts(c)
        titles = (
            "Subject",
            "Brief of complaint",
            "Grounds for appeal",
            "Relief sought",
        )
        ui = "\n\n".join(
            "<b>" + k + "</b>\n" + as_code(v) for k, v in zip(titles, values.values())
        )
        key = c["id"]
        rows = [
            [action("Edit details", "edit", key), action("Screenshots", "images", key)]
        ]
        needs = missing(c, pics)
        if not preview and not needs and not c.get("filed"):
            counts = [p["kind"] for p in pics]
            ui += (
                "\n\n<b>Verify the evidence</b>\n"
                + clean(c["ticket"])
                + "  •  "
                + clean(c["complaint"])
                + "  /  "
                + clean(c.get("reply", "No reply reported"))
            )
            ui += "\n" + ", ".join(f"{k} {counts.count(k)}" for k in KINDS)
            ui += "\nCheck that the first PDF will include the original complaint and any reply. Confirm the text is accurate and you have permission to use these records."
            rows.insert(
                0, [action("Generate my files", "make" + str(c["revision"]), key)]
            )
        elif needs:
            ui += "\n\nDraft only. Still needed\n" + clean(
                "\n".join(x[1] for x in needs)
            )
        elif not c.get("filed"):
            rows.insert(0, [action("Review & build", "review", key)])
        await self.tg.send(c["owner"], ui, kb(*rows), True)

    async def generate(self, c):
        u = c["owner"]
        key = c["id"]
        if c.get("filed"):
            raise Problem("This case was already filed.")
        async with self.compute:
            files = await asyncio.to_thread(build, c, self.db.pics(c, True))
        current = self.active(u, key)
        if current["revision"] != c["revision"]:
            raise Problem("The case changed. Check the draft again.")
        for name, data, cap in zip(
            ("Complaint.pdf", "Statement.pdf", "GAC.json"),
            files,
            (
                "1  /  Copy of complaint and decision",
                "2  /  Any other relevant information",
                "Browser helper only. Import this file to fill fields and attach both PDFs. Never upload JSON as evidence.",
            ),
        ):
            await self.tg.doc(
                u, c["user"] + "-" + name, data, "@" + c["user"] + "   •   " + cap
            )
        await self.tg.send(
            u,
            "Files ready. GAC has not received an appeal yet. Once the portal confirms submission, record the filing time below.",
            kb(
                [link("Open GAC", GAC), action("Form helper", "helper")],
                [action("Record filing", "filing", key), action("Text", "text", key)],
            ),
        )

    async def image(self, u, m):
        cap = m.get("caption", "").strip().split()
        target = None
        force = None
        for item in cap:
            if item.startswith("@"):
                target = username(item)
            elif item.lower().lstrip("#") in KINDS:
                force = item.lower().lstrip("#")
        group = (u, m.get("media_group_id"))
        if group[1] and group in self.groups:
            cid, old = self.groups[group]
            c = self.db.get(u, cid)
            if target and c["user"] != target:
                raise Problem("Use one account per album.")
            force = force or old
        else:
            c = self.db.open(u, target) if target else self.db.get(u)
            if group[1]:
                self.groups[group] = (c["id"], force)
                if len(self.groups) > 200:
                    self.groups.pop(next(iter(self.groups)))
        if c.get("filed"):
            raise Problem("This case is already filed. Send /status to see tracking.")
        f = m.get("document") or m.get("photo", [{}])[-1]
        if m.get("document") and not (
            f.get("mime_type", "").lower() in ("image/jpeg", "image/png", "image/webp")
            or f.get("file_name", "")
            .lower()
            .endswith((".png", ".jpg", ".jpeg", ".webp"))
        ):
            raise Problem(
                "Use JPG, PNG or WebP screenshots. Do not send passwords or OTPs."
            )
        return (u, c["id"], force, f)

    async def read_photo(self, planned):
        _, _, _, f = planned
        async with self.compute:
            raw = await self.tg.download(f)
            return await asyncio.to_thread(prepare, raw)

    def save_photo(self, planned, result):
        u, cid, force, _ = planned
        packed, info = result
        c = self.db.get(u, cid)
        response = self.db.attach(c, packed, info, force)
        self.pending[cid] = (time.monotonic() + 1.6, u, response)

    async def album(self, items):
        # Bind each item to a case in arrival order before starting concurrent work.
        plans = []
        for item in items:
            m = item["message"]
            u = m["chat"]["id"]
            if (
                m["chat"].get("type") != "private"
                or u not in self.owners
                or m.get("from", {}).get("id") != u
                or m["from"].get("is_bot")
            ):
                continue
            try:
                plans.append(await self.image(u, m))
            except Problem as e:
                await self.tg.send(u, str(e))
        self.running = {x[1] for x in plans}
        try:
            results = await asyncio.gather(
                *(self.read_photo(p) for p in plans), return_exceptions=True
            )
            for plan, result in zip(plans, results):
                try:
                    if isinstance(result, Problem):
                        raise result
                    if isinstance(result, BaseException):
                        raise Problem(
                            "A screenshot could not be processed. Check /images and resend the missing one."
                        )
                    self.save_photo(plan, result)
                except Problem as e:
                    await self.tg.send(plan[0], str(e))
        finally:
            self.running.clear()

    async def action(self, c, op):
        u = c["owner"]
        key = c["id"]
        self.pending.pop(key, None)
        self.db.select(c)
        if op == "edit":
            return await self.tg.send(u, EDIT, kb([action("Back", "pick", key)]))
        if op.startswith("ask_"):
            k = op[4:]
            if k not in PROMPTS:
                raise Problem("Reopen /status.")
            if k != "mail":
                self.db.select(c, k)
            return await self.tg.send(
                u, "@" + c["user"] + "   •   " + PROMPTS[k] + "\n/cancel to go back."
            )
        if op in ("review", "text"):
            return await self.review(c, op == "text")
        if op.startswith("make"):
            if op != "make" + str(c["revision"]):
                raise Problem(
                    "Your evidence or details changed. Review again with /build."
                )
            return await self.generate(c)
        if op == "images":
            images = self.db.pics(c)
            notes = [f"{p['id']}   {p['kind']}" for p in images]
            await self.tg.send(
                u,
                "@"
                + c["user"]
                + "  /  Saved screenshots\n"
                + ("\n".join(notes) or "None yet")
                + "\n\nUse /image 3 to view page 3. Use /image 3 reply to change its type, or /image 3 delete to remove it. Options are receipt, complaint, reply and notice. Check extracted details after changes.",
                self.controls(c),
            )
        elif op == "filing":
            if c.get("filed"):
                return await self.card(c)
            await self.tg.send(
                u,
                "Has GAC confirmed submission for @"
                + c["user"]
                + "? Record the time only after filing. To enter a previous time send /filed YYYY-MM-DD HH:MM #reference (IST).",
                kb(
                    [
                        action("Filed just now", "file_now", key),
                        action("Cancel", "pick", key),
                    ]
                ),
            )
        elif op == "file_now":
            await self.record(c, "")
        elif op == "confirm":
            await self.tg.send(
                u,
                "Can you log in and use @"
                + c["user"]
                + "? For an earlier recovery use /recovered 2026-12-27 15:45 or include a follower count with /recovered 2026-12-27 15:45 12800.",
                kb(
                    [
                        action("Yes, I have access", "restored", key),
                        action("Cancel", "pick", key),
                    ]
                ),
            )
        elif op == "restored":
            await self.confirm(c, "")
        elif op == "toggle":
            if c["stage"] not in ("paused", "filed", "seen"):
                raise Problem("This case is not being tracked.")
            if c["stage"] == "paused":
                c.update(stage="filed", next_check=0)
                c.pop("detected", None)
            else:
                c["stage"] = "paused"
            self.db.save(c)
            await self.card(c)
        elif op == "check":
            if c["stage"] != "filed":
                return await self.card(c)
            if not self.ig.enabled:
                return await self.card(c, CONFIG.message)
            if (
                c.get("checked")
                and time.time() - dt.datetime.fromisoformat(c["checked"]).timestamp()
                < 60
            ):
                return await self.card(
                    c, "Showing the latest check. Try again in a minute."
                )
            await self.check(c, True)
        elif op == "delete":
            await self.tg.send(
                u,
                "Delete all server records and screenshots for @"
                + c["user"]
                + "? Telegram copies must be removed separately.",
                kb(
                    [
                        action("Delete this case", "erase", key),
                        action("Keep", "pick", key),
                    ]
                ),
            )
        elif op == "erase":
            self.db.remove(c)
            await self.tg.send(
                u, "Deleted @" + c["user"] + " from this bot.", start_rows()
            )
        else:
            await self.card(c)

    async def record(self, c, arg):
        stamp, _, ref = arg.partition("#")
        c = file_case(c, when(stamp.strip()), ref.strip() or None)
        if not self.ig.enabled:
            c["result"] = CONFIG.message
        self.db.save(c)
        await self.card(c, "Filing time saved from your confirmation.")

    async def confirm(self, c, arg):
        parts = arg.split()
        count = None
        if parts and parts[-1].replace(",", "").isdigit():
            count = edit({}, "followers " + parts.pop())["followers"]
        c = recovered(c, when(" ".join(parts)), count)
        self.db.save(c)
        await self.card(c)

    async def check(self, c, manual=False):
        result = await self.ig.check(c)
        try:
            live = self.db.get(c["owner"], c["id"])
        except Problem:
            return
        if live["stage"] != "filed" or live.get("checked") != c.get("checked"):
            return
        c, notice = update(live, result, self.ig.interval)
        self.db.save(c, None if manual else notice)
        if manual:
            await self.card(c)

    async def handle(self, item):
        callback = item.get("callback_query")
        m = callback.get("message", {}) if callback else item.get("message", {})
        chat = m.get("chat", {})
        actor = (callback or m).get("from", {})
        u = actor.get("id")
        if (
            chat.get("type") != "private"
            or u != chat.get("id")
            or actor.get("is_bot", False)
        ):
            return
        if u not in self.owners:
            if m.get("text") in ("/start", "/id"):
                await self.tg.send(
                    u,
                    f"Private bot. Your Telegram user ID is {u}. The operator controls the allowlist.",
                )
            return
        try:
            if callback:
                try:
                    await self.tg.call(
                        "answerCallbackQuery", callback_query_id=callback["id"]
                    )
                except (ApiError, httpx.HTTPError):
                    pass
                op, _, cid = callback.get("data", "").partition(":")
                if op.startswith("list"):
                    return await self.listing(u, int(op[4:] or "0"))
                if op == "helper":
                    return await self.helper(u)
                if op == "help":
                    return await self.tg.send(u, HELP, start_rows())
                if not cid:
                    return
                if op == "pick":
                    c = self.db.get(u, cid)
                else:
                    c = self.active(u, cid)
                return await self.action(c, op)
            if m.get("photo") or m.get("document"):
                return await self.album([item])
            txt = m.get("text", "").strip()
            if not txt:
                return
            first = txt.split(maxsplit=1)
            cmd = first[0].lower().split("@")[0]
            arg = first[1].strip() if len(first) > 1 else ""
            if cmd in ("/start", "/help"):
                return await self.tg.send(u, HELP, start_rows())
            if cmd == "/id":
                return await self.tg.send(u, "Telegram user ID  " + str(u))
            if cmd in ("/cases", "/list"):
                return await self.listing(u)
            if cmd == "/helper":
                return await self.helper(u)
            if cmd == "/privacy":
                return await self.tg.send(
                    u,
                    f"Only add accounts you own or have permission to manage. Images stay in the bot's data volume for up to {self.days} days. Telegram keeps its own copies. The bot uses local OCR and stores case details until /delete. It never needs your Instagram password or the GAC OTP. Check mode  "
                    + self.ig.mode,
                )
            if (
                cmd == "/new"
                or txt.startswith(
                    ("@", "https://www.instagram.com/", "https://instagram.com/")
                )
                or re.fullmatch(r"[a-zA-Z][\w.]{1,29}", txt)
                and not self.db.current(u)[1]
            ):
                if cmd == "/new" and not arg:
                    return await self.tg.send(u, "Send @username.")
                candidate = arg if cmd == "/new" else txt
                lines = candidate.splitlines()
                c = self.db.open(u, username(lines[0]))
                if len(lines) > 1:
                    if c.get("filed"):
                        raise Problem("Already filed. See /status for this case.")
                    c = edit(c, "\n".join(lines[1:]))
                    c["revision"] += 1
                    self.db.save(c)
                return await self.card(c)
            cid, prompt = self.db.current(u)
            c = self.db.get(u, cid)
            self.pending.pop(c["id"], None)
            if cmd in (
                "/status",
                "/build",
                "/text",
                "/delete",
                "/cancel",
                "/images",
                "/check",
                "/pause",
                "/resume",
            ) or (cmd == "/edit" and not arg):
                if (
                    cmd == "/pause"
                    and c["stage"] == "paused"
                    or cmd == "/resume"
                    and c["stage"] != "paused"
                ):
                    return await self.card(c)
                return await self.action(
                    c,
                    {"/build": "review", "/pause": "toggle", "/resume": "toggle"}.get(
                        cmd, cmd[1:]
                    ),
                )
            if cmd == "/remind":
                if not arg.isdigit() or not 0 <= int(arg) <= 168:
                    raise Problem(
                        "Use /remind 12 for a check reminder every 12 hours or /remind 0 to turn it off."
                    )
                if c["stage"] != "filed":
                    raise Problem("Use reminders on a filed case.")
                n = int(arg)
                c.update(remind=n, due=time.time() + n * 3600)
                self.db.save(c)
                return await self.card(
                    c,
                    "Manual check reminders every " + str(n) + " hours."
                    if n
                    else "Reminders off.",
                )
            if cmd == "/filed":
                if not arg:
                    return await self.action(c, "filing")
                return await self.record(c, arg)
            if cmd == "/recovered":
                if not arg:
                    return await self.action(c, "confirm")
                return await self.confirm(c, arg)
            if cmd == "/image":
                spec = arg.split()
                if not spec or not spec[0].isdigit():
                    raise Problem("Use /images to find the page number.")
                num = int(spec[0])
                if len(spec) == 1:
                    pic = next(
                        (p for p in self.db.pics(c, True) if p["id"] == num), None
                    )
                    if not pic:
                        raise Problem("Page missing. Check /images.")
                    return await self.tg.doc(
                        u,
                        c["user"] + str(num) + ".jpg",
                        pic["data"],
                        f"@{c['user']} • {pic['kind']}",
                    )
                self.db.change_pic(c, num, spec[1])
                return await self.card(
                    c,
                    "Page updated. Check the extracted fields and clear any stale values using /edit.",
                )
            if re.fullmatch(r"\d{4,8}", txt) and not prompt:
                raise Problem(
                    "Please do not send login codes. Use followers followed by a count for follower updates."
                )
            if cmd == "/edit" and arg:
                lines = arg
            elif prompt and not txt.startswith("/") and cmd not in FIELDS:
                lines = prompt + " " + txt
            elif re.fullmatch(r"[Ss]-\s*\d{8,25}\.?", txt):
                lines = "ticket " + txt.rstrip(".")
            elif cmd.lstrip("/") in FIELDS or re.match(r"^[a-zA-Z_]+\s*[:=]", txt):
                lines = txt
            else:
                raise Problem(
                    "Use /help or send @username to select the right profile."
                )
            new = edit(c, lines)
            if c.get("filed") and any(
                c.get(k) != new.get(k)
                for k in FIELDS
                if k not in ("followers", "ig_id")
            ):
                raise Problem(
                    "This appeal already has a filing time. Only followers and ig_id can be changed."
                )
            if c.get("followers") != new.get("followers"):
                new["count_source"] = "entered"
            new["revision"] += 1
            self.db.save(new)
            self.db.select(new)
            await self.card(new)
        except Problem as error:
            await self.tg.send(u, str(error))

    async def flush(self):
        for cid, (until, u, status) in list(self.pending.items()):
            if time.monotonic() < until or cid in self.running:
                continue
            self.pending.pop(cid, None)
            if cid == self.db.current(u)[0]:
                await self.card(
                    self.db.get(u, cid),
                    "Screenshot queue complete. Last page • " + status,
                )

    async def tick(self):
        if time.time() - self.last_daily > 3600:
            self.db.expire(self.days)
            self.last_daily = time.time()
        rows = self.db.db.execute(
            "SELECT o.id AS msg_id,o.message,c.body FROM outbox o JOIN cases c ON c.id=o.cid LIMIT 5"
        ).fetchall()
        for r in rows:
            c = json.loads(r["body"])
            if c["owner"] in self.owners and c["stage"] in ("seen", "filed"):
                try:
                    await self.tg.send(
                        c["owner"],
                        r["message"],
                        kb(
                            [
                                link("Open Instagram", PROFILE.format(c["user"])),
                                action("View case", "pick", c["id"]),
                            ]
                        ),
                    )
                except (httpx.HTTPError, ApiError):
                    continue
            with self.db.db:
                self.db.db.execute("DELETE FROM outbox WHERE id=?", (r["msg_id"],))
        for c in self.db.all():
            if (
                c["owner"] in self.owners
                and c["stage"] == "filed"
                and c.get("remind")
                and time.time() >= c.get("due", 0)
            ):
                c["due"] = time.time() + c["remind"] * 3600
                self.db.save(
                    c,
                    "Manual check reminder for @"
                    + c["user"]
                    + "\n"
                    + PROFILE.format(c["user"])
                    + "\nVerify access in Instagram. If restored, open the case and use /recovered.",
                )
        if self.ig.enabled:
            for c in self.db.all():
                if (
                    c["owner"] in self.owners
                    and c["stage"] == "filed"
                    and c.get("next_check", 0) <= time.time()
                ):
                    await self.check(c)
                    break


async def worker(fn, delay):
    while True:
        try:
            await fn()
        except Exception as exc:
            print("Worker will retry", type(exc).__name__, flush=True)
        await asyncio.sleep(delay)


async def run():
    os.umask(0o077)
    allow = {int(x.strip()) for x in os.getenv("OWNER_IDS", "").split(",") if x.strip()}
    db = DB(os.getenv("DATA_DIR", "data"))
    days = max(1, min(90, int(os.getenv("KEEP_DAYS", "14"))))
    async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
        tg = Telegram(client, os.getenv("BOT_TOKEN", "").strip())
        desk = Desk(db, tg, Instagram(client), allow, days)
        print(f"Appeal Desk • {len(allow)} allowed users • {desk.ig.mode}", flush=True)
        if not allow:
            print(
                "ID-only setup. Send /id privately, set OWNER_IDS, and restart.",
                flush=True,
            )
        commands = {
            "start": "Start or see the workflow",
            "cases": "Select a saved account",
            "status": "Check this case",
            "edit": "Add case details",
            "images": "Review evidence",
            "text": "Copy the English draft",
            "build": "Review and generate the appeal pack",
            "helper": "Get the GAC browser helper",
            "filed": "Record a confirmed appeal",
            "check": "Check the Instagram profile",
            "remind": "Manual check reminder in hours",
            "recovered": "Record restored access",
            "pause": "Pause checks",
            "resume": "Resume checks",
            "privacy": "Data and retention",
            "delete": "Delete the selected case",
            "id": "Show my Telegram ID",
        }
        try:
            await tg.call(
                "setMyCommands",
                commands=[dict(command=k, description=v) for k, v in commands.items()],
            )
        except (ApiError, httpx.HTTPError):
            print("Telegram menu setup unavailable. Check your token.", flush=True)
        tasks = [
            asyncio.create_task(worker(desk.tick, 3)),
            asyncio.create_task(worker(desk.flush, 0.7)),
        ]
        offset = int(db.kv("offset") or 0)
        try:
            while True:
                try:
                    updates = await tg.call(
                        "getUpdates",
                        offset=offset,
                        timeout=25,
                        allowed_updates=["message", "callback_query"],
                        limit=20,
                    )
                    while updates:
                        item = updates.pop(0)
                        batch = [item]
                        group = item.get("message", {}).get("media_group_id")
                        if group:
                            while (
                                updates
                                and len(batch) < 10
                                and updates[0].get("message", {}).get("media_group_id")
                                == group
                            ):
                                batch.append(updates.pop(0))
                        try:
                            if group:
                                await desk.album(batch)
                            else:
                                await desk.handle(item)
                        except Exception as exc:
                            print("Update failed", type(exc).__name__, flush=True)
                            user = (
                                item.get("message", item.get("callback_query", {}))
                                .get("from", {})
                                .get("id")
                            )
                            if user in allow:
                                try:
                                    await tg.send(
                                        user,
                                        "This step failed. Use /status to see what was saved. Retry with /build if needed.",
                                    )
                                except (ApiError, httpx.HTTPError):
                                    pass
                        offset = batch[-1]["update_id"] + 1
                        db.kv("offset", offset)
                except ApiError as e:
                    print(
                        "Check token, webhook and replica count. Bot API status",
                        str(e),
                        flush=True,
                    )
                    await asyncio.sleep(12)
                except (httpx.HTTPError, ValueError):
                    print("Telegram unavailable. Retrying.", flush=True)
                    await asyncio.sleep(6)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
