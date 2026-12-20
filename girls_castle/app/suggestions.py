"""Members' improvement suggestions <-> GitHub issues.

Flow: a member sends a suggestion -> it is saved here (status "pending") and copied to a GitHub issue with the
labels "suggestion" + "pending-review" -> the dev team reads it -> an admin approves or rejects it on the site
(or the team adds the "approved" / "rejected" label on GitHub and the admin presses "Update from GitHub")
-> only approved suggestions are worked on. When the issue is closed as completed, the suggestion becomes "done".

Settings (environment only, never in the code): SUGGESTIONS_GITHUB_TOKEN, SUGGESTIONS_GITHUB_REPO. Without a token nothing is sent and
the admin page still works. The repository may be public, so the issue never carries the member's name or email,
and emails / phone numbers in the text are masked.
"""
import json
import re
import urllib.error
import urllib.request

from flask import current_app

API = "https://api.github.com/repos/{repo}/issues"
LABEL_BASE = "suggestion"
LABEL_FOR_STATUS = {"pending": "pending-review", "approved": "approved", "rejected": "rejected", "done": "done"}
STATUS_LABELS = set(LABEL_FOR_STATUS.values())

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"\+?\d[\d\s\-()]{7,}\d")


class GitHubError(Exception):
    pass


def enabled():
    return bool(current_app.config.get("SUGGESTIONS_GITHUB_TOKEN") and current_app.config.get("SUGGESTIONS_GITHUB_REPO"))


def clean(text):
    """Mask contact details and stop @mentions from pinging GitHub users."""
    text = _EMAIL.sub("[email hidden]", text or "")
    text = _PHONE.sub("[number hidden]", text)
    return text.replace("@", "@\u200b")


def _call(method, path="", payload=None):
    cfg = current_app.config
    url = API.format(repo=cfg["SUGGESTIONS_GITHUB_REPO"]) + path
    req = urllib.request.Request(url, method=method, data=json.dumps(payload).encode() if payload is not None else None,
                                 headers={"Authorization": f"Bearer {cfg['SUGGESTIONS_GITHUB_TOKEN']}",
                                          "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28",
                                          "Content-Type": "application/json",
                                          "User-Agent": "girls-castle-suggestions"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            body = r.read().decode()
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as e:
        raise GitHubError(f"GitHub {e.code}: {e.read().decode(errors='ignore')[:160]}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise GitHubError(f"GitHub unreachable: {e}"[:200]) from e


def _labels(s):
    return [LABEL_BASE, f"type: {s.category}", f"area: {s.area}", LABEL_FOR_STATUS[s.status]]


def issue_body(s):
    importance = {1: "nice to have / إضافة لطيفة", 2: "helpful / مفيدة", 3: "very important / مهمة جداً"}.get(s.importance, "—")
    quoted = "\n".join("> " + line for line in clean(s.body).splitlines()) or "> —"
    return (f"**Suggestion {s.ref}** from the in-platform improvement survey (اقتراح من استبيان تطوير المنصة)\n\n"
            f"| | |\n|---|---|\n| Type / النوع | {s.category} |\n| Area / القسم | {s.area} |\n"
            f"| Importance / الأهمية | {importance} |\n\n{quoted}\n\n---\n"
            "Status: **pending review**. Do not start work yet. Approve on the site (Admin > Members > Suggestions) "
            "or add the `approved` label here; reject with the `rejected` label.\n"
            "الحالة: **بانتظار المراجعة**. لا يبدأ العمل قبل الاعتماد.\n\n"
            "_The member's name and contact details are kept on the platform only._")


def _record(s, fn):
    """Run one GitHub step; keep the error on the suggestion instead of breaking the page."""
    if not enabled():
        return False
    try:
        fn()
    except GitHubError as e:
        current_app.logger.warning("suggestion %s: %s", s.id, e)
        s.sync_error = str(e)[:255]
        return False
    s.sync_error = None
    return True


def send(s):
    """Create the GitHub issue for a suggestion (once). Returns True when it exists on GitHub."""
    if s.issue_number:
        return True

    def go():
        data = _call("POST", "", {"title": f"[{s.ref}] {clean(s.title)}"[:200], "body": issue_body(s), "labels": _labels(s)})
        s.issue_number, s.issue_url = data.get("number"), data.get("html_url")
    return _record(s, go)


def push_status(s):
    """Mirror the site's decision on the issue: labels, a short comment, and close it when rejected or done."""
    if not s.issue_number:
        return send(s)

    def go():
        n = f"/{s.issue_number}"
        current = [lb["name"] for lb in _call("GET", n).get("labels", [])]
        keep = [lb for lb in current if lb not in STATUS_LABELS]
        patch = {"labels": keep + [LABEL_FOR_STATUS[s.status]]}
        if s.status == "rejected":
            patch.update(state="closed", state_reason="not_planned")
        elif s.status == "done":
            patch.update(state="closed", state_reason="completed")
        else:
            patch.update(state="open")
        _call("PATCH", n, patch)
        msg = {"approved": "✅ Approved by the platform team: work can start now. / تم الاعتماد: يمكن بدء العمل.",
               "rejected": "Not planned for now. / غير معتمد حالياً.",
               "done": "Done and live. / تم التنفيذ.",
               "pending": "Back to review. / أعيد للمراجعة."}[s.status]
        if s.admin_note:
            msg += "\n\n" + "\n".join("> " + line for line in clean(s.admin_note).splitlines())
        _call("POST", f"{n}/comments", {"body": msg})
    return _record(s, go)


def status_from_issue(issue, current):
    """What the GitHub issue says the status should be (labels win; a closed issue means done or rejected)."""
    labels = {lb["name"] for lb in issue.get("labels", [])}
    if issue.get("state") == "closed":
        if "rejected" in labels or issue.get("state_reason") == "not_planned":
            return "rejected"
        return "done"
    for status in ("done", "rejected", "approved"):
        if LABEL_FOR_STATUS[status] in labels:
            return status
    return current


def pull(s):
    """Read the issue back. Returns the new status if the dev team changed it on GitHub, else None."""
    if not s.issue_number:
        return None
    result = {}

    def go():
        result["status"] = status_from_issue(_call("GET", f"/{s.issue_number}"), s.status)
    if _record(s, go) and result["status"] != s.status:
        return result["status"]
    return None
