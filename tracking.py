"""Instagram status signals. Never equate an HTTP error with a disabled account."""

import os
import re
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from appeal import PROFILE, Problem, elapsed, now, show


def report(c):
    status = {
        "draft": "Draft",
        "filed": "Appeal filed",
        "seen": "Profile visible • confirm access",
        "recovered": "Recovery confirmed",
        "paused": "Checks paused",
    }[c["stage"]]
    lines = [f"{status}   /   @{c['user']}", PROFILE.format(c["user"])]
    if c.get("reference"):
        lines.append("GAC number  " + c["reference"])
    if c.get("filed"):
        lines.append("Appeal filed  " + show(c["filed"]))
    if c.get("detected"):
        lines.append("First seen  " + show(c["detected"]))
        lines.append("Time to detection  " + elapsed(c["filed"], c["detected"]))
    if c.get("recovered"):
        lines.append("Recovered  " + show(c["recovered"]) + " (owner reported)")
        lines.append("Time to recovery  " + elapsed(c["filed"], c["recovered"]))
    if c.get("followers") is not None:
        lines.append(
            f"Followers  {c['followers']:,} ({c.get('count_source', 'entered')})"
        )
    else:
        lines.append("Followers  unavailable")
    if c.get("checked"):
        lines.append("Last check  " + show(c["checked"]))
    if c["stage"] == "filed" and c.get("result"):
        lines.append(c["result"])
    if c["stage"] == "seen":
        lines.append(
            "A visible username alone cannot prove access. Open Instagram and confirm you can use this account."
        )
    return "\n".join(lines)


def file_case(c, stamp, reference=None):
    if c.get("filed"):
        raise Problem(
            "This case already has a filing time. Use /status. Do not file it twice."
        )
    if c.get("complaint") and stamp.date().isoformat() < c["complaint"]:
        raise Problem(
            "The filing time is earlier than the Meta complaint. Check /edit."
        )
    if c.get("reply") and stamp.date().isoformat() < c["reply"]:
        raise Problem("The filing time is earlier than the Meta reply. Check /edit.")
    if reference and not re.fullmatch(r"[0-9A-Za-z./-]{3,44}", reference):
        raise Problem("Check your GAC reference, for example 12345/2026.")
    return dict(
        c, filed=stamp.isoformat(), stage="filed", reference=reference, next_check=0
    )


def recovered(c, stamp, count=None):
    if c["stage"] not in ("seen", "filed", "paused"):
        raise Problem("Use /filed first with the actual appeal time.")
    if stamp.isoformat() < c["filed"]:
        raise Problem("Recovery cannot precede the appeal time.")
    out = dict(c, stage="recovered", recovered=stamp.isoformat())
    if count is not None:
        out.update(followers=count, count_source="entered")
    return out


@dataclass(frozen=True)
class Result:
    state: str
    message: str
    followers: int | None = None
    ig_id: str | None = None


UNKNOWN = Result(
    "unknown",
    "No verified profile signal. A personal, private or restricted profile may be outside API coverage.",
)
CONFIG = Result(
    "config",
    "Instagram checks are off. Add the Meta API settings, or check the profile and confirm access manually.",
)
AUTH = Result(
    "auth",
    "Instagram lookup needs attention. Check the token, permissions and monitoring account ID.",
)
WAIT = Result(
    "wait", "Instagram asked the bot to wait. Automatic checks will slow down."
)


class Instagram:
    def __init__(self, client, env=None):
        env = os.environ if env is None else env
        self.client = client
        self.monitor = env.get("IG_USER_ID", "").strip()
        self.token = env.get("IG_ACCESS_TOKEN", "").strip()
        self.version = env.get("GRAPH_VERSION", "v27.0").strip()
        self.interval = max(180, int(env.get("CHECK_SECONDS", "600")))
        self.endpoint = env.get("PROFILE_API_URL", "").strip()
        self.key = env.get("PROFILE_API_KEY", "").strip()
        self.blocked_until = 0
        if not re.fullmatch(r"v\d{1,3}\.\d", self.version):
            raise ValueError("Invalid GRAPH_VERSION")
        if self.monitor and not self.monitor.isdigit():
            raise ValueError("Invalid IG_USER_ID")
        if self.endpoint:
            p = urlsplit(self.endpoint)
            if (
                p.scheme != "https"
                or not p.hostname
                or p.username
                or p.password
                or p.query
                or p.fragment
            ):
                raise ValueError(
                    "PROFILE_API_URL must be an HTTPS endpoint without query or credentials."
                )

    @property
    def mode(self):
        if self.endpoint:
            return "Authorized profile service"
        return (
            "Meta Business Discovery"
            if self.monitor and self.token
            else "Manual profile check"
        )

    @property
    def enabled(self):
        return bool(self.endpoint or (self.monitor and self.token))

    async def check(self, c):
        if not self.enabled:
            return CONFIG
        if time.time() < self.blocked_until:
            return WAIT
        name = c["user"]
        if self.endpoint:
            url = self.endpoint
            params = {"username": name}
            token = self.key
        else:
            url = f"https://graph.facebook.com/{self.version}/{self.monitor}"
            params = {
                "fields": "business_discovery.username("
                + name
                + "){username,followers_count,id}"
            }
            token = self.token
        try:
            res = await self.client.get(
                url,
                params=params,
                headers={"Authorization": "Bearer " + token} if token else {},
                follow_redirects=False,
                timeout=12,
            )
            if res.status_code == 429:
                self.blocked_until = time.time() + max(
                    3600,
                    int(res.headers.get("Retry-After", "0"))
                    if res.headers.get("Retry-After", "").isdigit()
                    else 3600,
                )
                return WAIT
            if res.status_code in (401, 403):
                return AUTH
            if res.status_code >= 500:
                return Result("error", "Instagram lookup is temporarily unavailable.")
            data = res.json()
            if not isinstance(data, dict):
                return UNKNOWN
            if isinstance(data.get("error"), dict):
                code = data["error"].get("code")
                if code in (4, 17, 32, 613, 80001):
                    self.blocked_until = time.time() + 3600
                    return WAIT
                if code in (10, 102, 190, 200):
                    return AUTH
                return UNKNOWN
            if res.status_code != 200:
                return UNKNOWN
            row = data if self.endpoint else data.get("business_discovery")
            if not isinstance(row, dict) or (
                self.endpoint and row.get("active") is not True
            ):
                return UNKNOWN
            if str(row.get("username", "")).lower() != name:
                return UNKNOWN
            identity = str(row.get("id", ""))
            if not identity.isdigit():
                return UNKNOWN
            if c.get("ig_id") and identity != c["ig_id"]:
                return Result(
                    "different",
                    "The username is visible with a different Instagram ID. Confirm the identity manually.",
                )
            n = row.get("followers_count")
            if type(n) is not int or n < 0:
                n = None
            return Result(
                "visible", "Instagram returned the requested username.", n, identity
            )
        except (httpx.HTTPError, ValueError, TypeError):
            return Result(
                "error", "Could not verify the profile. The bot will retry later."
            )


def update(c, result, interval):
    t = now().isoformat()
    previous = c.get("signal")
    delay = {
        "wait": 3600,
        "auth": 21600,
        "config": 86400,
        "error": max(900, interval * 2),
    }.get(result.state, interval)
    new = dict(
        c,
        checked=t,
        result=result.message,
        signal=result.state,
        next_check=int(time.time()) + delay,
    )
    alert = None
    if result.state == "visible" and c["stage"] == "filed":
        new.update(stage="seen", detected=t, seen_id=result.ig_id)
        if result.followers is not None:
            new.update(followers=result.followers, count_source="profile check")
        alert = report(new)
    elif result.state in ("auth", "different", "wait") and previous != result.state:
        alert = "@" + c["user"] + " • " + result.message
    return new, alert
