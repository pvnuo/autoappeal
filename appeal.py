"""Evidence extraction and English appeal drafts. No network access."""

import datetime as dt
import io
import os
import re
import subprocess
from zoneinfo import ZoneInfo

from PIL import Image, ImageOps

IST = ZoneInfo("Asia/Kolkata")
GAC = "https://gac.gov.in/"
PROFILE = "https://www.instagram.com/{}/"
KINDS = ("receipt", "complaint", "reply", "notice")
POLICIES = (
    "Account Integrity",
    "Fraud and Deception",
    "Spam",
    "Intellectual Property",
    "Bullying and Harassment",
    "Community Standards",
)
FIELDS = (
    "ticket",
    "complaint",
    "reply",
    "disabled",
    "policy",
    "review",
    "response",
    "note",
    "name",
    "followers",
    "ig_id",
    "category",
    "contact",
)


class Problem(ValueError):
    """An error safe to display in Telegram."""


def username(s):
    s = str(s).strip().lower()
    s = (
        re.sub(r"^https?://(?:www\.)?instagram\.com/", "", s)
        .removeprefix("@")
        .removesuffix("/")
    )
    if not re.fullmatch(r"(?!\.)(?!.*\.\.)[a-z0-9._]{1,30}(?<!\.)", s) or s in (
        "reels",
        "accounts",
        "explore",
        "stories",
        "direct",
        "p",
        "reel",
    ):
        raise Problem("Use a single Instagram username, such as @example_account.")
    return s


def now():
    return dt.datetime.now(IST).replace(microsecond=0)


def date(s):
    s = re.sub(r"\s+", " ", s.strip()).replace("Sept ", "Sep ")
    for fmt in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d %B %Y",
        "%d %b %Y",
        "%B %d, %Y",
        "%b %d, %Y",
        "%B %d %Y",
        "%b %d %Y",
    ):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise Problem("Please use a full date, for example 2026-12-24 or 24/12/2026.")


def when(s):
    if not s or s.lower() == "now":
        return now()
    try:
        d, t = s.rsplit(" ", 1)
        result = dt.datetime.combine(date(d), dt.time.fromisoformat(t), tzinfo=IST)
        if result > now() + dt.timedelta(seconds=60):
            raise ValueError
        return result
    except (ValueError, TypeError):
        raise Problem("Use a past date and time in India, such as 2026-12-24 15:30.")


def day(s):
    return date(s).strftime("%d %B %Y")


def show(iso):
    return (
        dt.datetime.fromisoformat(iso)
        .astimezone(IST)
        .strftime("%d %b %Y, %H:%M:%S IST")
    )


def elapsed(a, b):
    t = max(
        0,
        int(
            (
                dt.datetime.fromisoformat(b) - dt.datetime.fromisoformat(a)
            ).total_seconds()
        ),
    )
    return f"{t // 86400}d {t // 3600 % 24}h {t // 60 % 60}m {t % 60}s"


def edit(c, lines):
    out = c.copy()
    for line in lines.strip().splitlines():
        if not line.strip():
            continue
        m = re.fullmatch(r"/?([a-zA-Z_]+)(?:\s*[:=]\s*|\s+)(.+)", line.strip())
        if not m or m[1].lower() not in FIELDS:
            raise Problem(
                "One field per line, e.g. ticket S-1234567890. Send /edit for all the fields."
            )
        key, value = m[1].lower(), m[2].strip()
        if value == "-":
            out.pop(key, None)
            continue
        if key == "ticket":
            value = re.sub(r"\s+", "", value).upper()
            if value.isdigit():
                value = "S-" + value
            if not re.fullmatch(r"[A-Z0-9-]{6,45}", value) or not re.search(
                r"\d", value
            ):
                raise Problem(
                    "Copy the exact complaint number from Meta's acknowledgement."
                )
        elif key in ("complaint", "disabled", "reply"):
            d = date(value)
            if d > now().date():
                raise Problem("This date is in the future. Please check the year.")
            value = d.isoformat()
        elif key in ("review", "response", "category"):
            opts = {
                "review": ("yes", "no", "unknown"),
                "response": ("closed", "upheld", "other", "none"),
                "category": ("page", "other"),
            }[key]
            value = value.lower()
            if value not in opts:
                raise Problem(f"Choose {key} from " + ", ".join(opts) + ".")
        elif key in ("ig_id", "followers"):
            value = value.replace(",", "")
            if not re.fullmatch(r"\d{1,24}", value):
                raise Problem("Use digits only.")
            if key == "followers":
                value = int(value)
        elif key == "note" and len(value.split()) > 100:
            raise Problem("Keep your case note under 100 words.")
        elif len(value) > {"note": 380, "name": 85, "policy": 70, "contact": 295}.get(
            key, 80
        ):
            raise Problem("Please shorten the " + key + " field.")
        out[key] = value
    if (
        out.get("disabled")
        and out.get("complaint")
        and out["disabled"] > out["complaint"]
    ):
        raise Problem(
            "The disablement date is later than the grievance. Verify the sequence of events."
        )
    if out.get("reply") and out.get("complaint") and out["reply"] < out["complaint"]:
        raise Problem(
            "The reply date precedes the complaint. Check the dates in the email headers."
        )
    if out.get("response") == "none" and out.get("reply"):
        raise Problem(
            "A reply date is present. Use response other, or remove the date with reply -."
        )
    return out


DATE_RE = (
    r"(?:\d{1,2}\s+[A-Za-z]{3,9}\s+20\d\d|[A-Za-z]{3,9}\s+\d{1,2},?\s+20\d\d|"
    r"\d{1,2}/\d{1,2}/20\d\d|20\d\d-\d{2}-\d{2})"
)


def parse_ocr(s):
    """Only infer a date when its label identifies the event."""
    s = " ".join(s.replace("’", "'").split())
    low = s.lower()
    if re.search(
        r"\b(?:one.time (?:pass(?:code|word)|code)|verification code|login code|authentication code|security code|your otp)\b.{0,45}\b\d{4,8}\b",
        low,
    ):
        raise Problem(
            "This looks like a security code. It was discarded. Send only appeal evidence."
        )
    if any(
        t in low
        for t in (
            "pinned message",
            "unread messages",
            "send number code",
            "login on my acc",
        )
    ):
        raise Problem(
            "Private chat detected and discarded. Use the original email or Instagram notice."
        )
    if re.search(r"\bappeal number\b", low) and re.search(
        r"\b(?:appellant|gac\.gov|under process)\b", low
    ):
        return "gac", {}, set()
    fields = {}
    ids = set(
        re.findall(
            r"(?:complaint\s*(?:number\s*(?:is)?|#)\s*[:#-]?\s*(?:s\s*-\s*)?|(?<![\w.])s\s*-\s*)(\d{9,23})\b",
            low,
        )
    )
    if len(ids) > 1:
        raise Problem(
            "Two complaint references found. Please separate the messages by account."
        )
    if ids:
        fields["ticket"] = "S-" + next(iter(ids))
    seen = set()
    for item in re.findall(
        r"(?:no longer have access to\s+@?|my instagram account\s+@|url\s*:\s*https?://(?:www\.)?instagram\.com/|(?:disabled your account|take action or lose access to),\s+@?)([a-z0-9._]{1,30})",
        low,
    ):
        try:
            seen.add(username(item.rstrip(".")))
        except Problem:
            pass
    decline = "can't support this type" in low or "further action on this report" in low
    submitted = any(
        k in low
        for k in (
            "why are you reporting",
            "you are reporting content",
            "dear meta grievance",
            "contact information :",
            "electronic signature",
        )
    )
    receipt = any(
        k in low
        for k in (
            "grievance officer complaint",
            "received a report",
            "complaint number is",
            "emergency requests",
        )
    )
    generic = any(
        k in low
        for k in (
            "other requests",
            "additional resources",
            "reporting an impostor",
            "information about pages",
            "if the links above",
            "information about login",
        )
    )
    disabled = any(
        k in low
        for k in (
            "we've disabled",
            "we disabled",
            "account disabled on",
            "why we suspended",
            "we've suspended",
            "your account has been",
            "we've reviewed",
            "no longer have access",
            "account integrity",
            "fraud and deception",
        )
    )
    if decline:
        kind = "reply"
        fields["response"] = "closed"
    elif submitted or re.search(
        r"\bmy instagram account\s+@[a-z0-9._]{1,30}\s+was (?:disabled|suspended)\b",
        low,
    ):
        kind = "complaint"
    elif receipt or ids or generic:
        kind = "receipt"
    elif disabled:
        kind = "notice"
    else:
        kind = "unknown"
    if "page_group_access" in low:
        fields["category"] = "page"
    if (
        "cannot request another review" in low
        or "in-app appeal has already been rejected" in low
    ):
        fields["review"] = "yes"
    if kind in ("notice", "complaint"):
        for item in POLICIES:
            if item.lower() in low:
                fields["policy"] = item
                break
    matches = [
        (
            "disabled",
            r"(?:account disabled on|was disabled on|disabled your account on)\s+("
            + DATE_RE
            + r")",
        ),
    ]
    if kind in ("receipt", "reply") and not (decline and submitted):
        matches.append(
            (
                "reply" if decline else "complaint",
                r"\bdate\s*:?\s*(" + DATE_RE + r")\s+at\b",
            )
        )
    for key, pattern in matches:
        d = re.search(pattern, s, re.I)
        if d:
            try:
                parsed = date(d[1])
                if parsed <= now().date():
                    fields[key] = parsed.isoformat()
            except Problem:
                pass
    return kind, fields, seen


def prepare(raw):
    """Normalise image encoding for the PDF and run offline OCR without saving raw OCR."""
    try:
        with Image.open(io.BytesIO(raw)) as pic:
            if (
                pic.format not in ("PNG", "JPEG", "WEBP")
                or pic.width * pic.height > 20000000
                or getattr(pic, "is_animated", False)
            ):
                raise Problem("Use a still JPEG, PNG or WebP up to 20 megapixels.")
            if min(pic.size) < 110:
                raise Problem("Send a clearer full-size screenshot.")
            pic = ImageOps.exif_transpose(pic).convert("RGB")
            pic.thumbnail((1650, 3600), Image.Resampling.LANCZOS)
            image = io.BytesIO()
            pic.save(image, "JPEG", quality=92)
            gray = pic.convert("L")
            gray.thumbnail((980, 2450))
            if gray.resize((1, 1)).getpixel((0, 0)) < 115:
                gray = ImageOps.invert(gray)
            tmp = io.BytesIO()
            gray.save(tmp, "PNG", compress_level=1)
    except Problem:
        raise
    except Exception as exc:
        raise Problem("I could not read that image. Send a JPG, PNG or WebP.") from exc
    try:
        proc = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6"],
            input=tmp.getvalue(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=22,
            env=dict(os.environ, OMP_THREAD_LIMIT="1"),
        )
        if proc.returncode:
            raise OSError("OCR failed")
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Problem(
            "Local OCR failed. Send a smaller screenshot and check the Tesseract installation."
        ) from exc
    return image.getvalue(), parse_ocr(proc.stdout.decode("utf-8", "ignore"))


def missing(c, photos):
    # A draft is still available if anything here is missing.
    m = []
    for k, desc in [
        ("ticket", "Meta complaint number"),
        ("complaint", "complaint date"),
    ]:
        if not c.get(k):
            m.append((k, desc))
    if c.get("disabled") and c.get("complaint") and c["disabled"] > c["complaint"]:
        m.append(
            ("disabled", "verify disablement date, which follows the complaint date")
        )
    if c.get("response") == "none":
        if c.get("complaint") and (now().date() - date(c["complaint"])).days < 30:
            m.append(
                (
                    "response",
                    "No reply yet. Check GAC's no-response timing before filing.",
                )
            )
    elif not c.get("reply"):
        m.append(("reply", "date of Meta's response"))
    if not any(p["kind"] in KINDS[:3] for p in photos):
        m.append(("mail", "complaint email or screenshot"))
    return m


def drafts(c):
    u = "@" + c["user"]
    policy = c.get("policy", "")
    reason = (" under its " + policy + " policy") if policy else ""
    when_d = (" on " + day(c["disabled"])) if c.get("disabled") else ""
    subject = f"Appeal under Rule 3A against disablement of Instagram account {u}"
    intro = f"Instagram disabled my account {u}{when_d}{reason}."
    review = (
        " Instagram rejected my in-app appeal and I could not request another review."
        if c.get("review") == "yes"
        else ""
    )
    first = " I contacted Meta's Indian Grievance Officer"
    if c.get("complaint"):
        first += " on " + day(c["complaint"])
    if c.get("ticket"):
        first += " under complaint " + c["ticket"]
    first += "."
    if c.get("category") == "page":
        first += " The form recorded Page/Group Access, but my written complaint concerned my disabled Instagram account."
    reason_response = {
        "closed": " Meta said that it could not handle this request through that channel and would take no further action.",
        "upheld": " Meta upheld the decision. I am asking for a review of its reasons.",
        "none": " I have not received a response to my complaint.",
        "other": " I received a reply from Meta, but my complaint remains unresolved.",
    }.get(c.get("response", "other" if c.get("reply") else "unknown"), "")
    summary = (
        intro
        + review
        + first
        + reason_response
        + " I request an independent review of this decision."
    )
    why = "I am appealing under Rule 3A of the Information Technology (Intermediary Guidelines and Digital Media Ethics Code) Rules, 2021."
    if c.get("response") == "closed":
        why += (
            " Meta's reply addressed the channel I used. It did not explain which activity on "
            + u
            + " led to the disablement."
        )
    elif c.get("response") == "none":
        why += (
            " I have not received a decision explaining how Meta assessed my complaint."
        )
    else:
        why += (
            " I ask the Committee to examine whether Meta correctly applied its rules to "
            + u
            + "."
        )
    if c.get("note"):
        why += "\n\n" + c["note"]
    why += "\n\n"
    if policy.lower() == "account integrity":
        why += "If Meta relied on a prior restriction or a link to another account, please verify the dates, the connection to my account and the activity said to have breached the restriction."
    elif "fraud" in policy.lower() or "deception" in policy.lower():
        why += "Please identify the specific content or interaction that Meta considered deceptive and review it in context."
    else:
        why += "Please identify the activity in question and review it in context against the applicable policy."
    if c.get("review") == "yes":
        why += " I have no further in-app review option."
    why += " These details would allow me to respond to the specific concern."
    relief = f"I respectfully request the Grievance Appellate Committee to direct Meta to conduct a fresh manual review of {u}, preserve my available account data, content and follower list during the review, and restore access if the decision was made in error. If the decision is upheld, please provide written reasons identifying the relevant activity, dates and policy provision."
    if len(subject) > 100 or len(summary) > 1000 or len(why.split()) > 250:
        raise Problem(
            "Please shorten your case note or policy to fit the portal limits."
        )
    return dict(subject=subject, brief=summary, why=why, relief=relief)
