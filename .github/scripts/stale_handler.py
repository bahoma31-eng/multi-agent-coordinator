"""وكيل معالجة Issues الراكدة — يُنبّه على Issues بلا نشاط ويُغلق المهجورة"""
import os
import requests
from datetime import datetime, timedelta, timezone

TOKEN = os.environ["GITHUB_TOKEN"]
REPO = os.environ["REPO"]

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28"
}

API = f"https://api.github.com/repos/{REPO}"

STALE_DAYS = 14      # بعد 14 يوماً تُعتبر راكدة
CLOSE_DAYS = 30      # بعد 30 يوماً تُغلق


def get_open_issues() -> list[dict]:
    issues = requests.get(
        f"{API}/issues",
        headers=HEADERS,
        params={"state": "open", "per_page": 100}
    ).json()
    return [i for i in issues if isinstance(i, dict) and "pull_request" not in i]


def days_since(date_str: str) -> int:
    dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
    return (datetime.now(timezone.utc) - dt).days


def is_stale_label_present(issue: dict) -> bool:
    return any(l["name"] == "stale" for l in issue.get("labels", []))


def ensure_stale_label():
    existing = requests.get(f"{API}/labels", headers=HEADERS).json()
    names = [l["name"] for l in existing if isinstance(l, dict)]
    if "stale" not in names:
        requests.post(f"{API}/labels", headers=HEADERS,
                      json={"name": "stale", "color": "9e9e9e",
                            "description": "بلا نشاط لأكثر من 14 يوماً"})


def mark_stale(issue_number: int):
    requests.post(
        f"{API}/issues/{issue_number}/labels",
        headers=HEADERS,
        json={"labels": ["stale"]}
    )
    requests.post(
        f"{API}/issues/{issue_number}/comments",
        headers=HEADERS,
        json={"body": (
            "## 🧹 وكيل معالجة Issues الراكدة\n\n"
            f"لم يكن هناك نشاط على هذه الـ Issue منذ **{STALE_DAYS} يوماً**.\n\n"
            f"إذا كانت لا تزال ذات صلة، يرجى:\n"
            f"- إضافة تعليق يؤكد أنها لا تزال مفتوحة\n"
            f"- أو إغلاقها يدوياً إن تم حلها\n\n"
            f"سيتم **إغلاقها تلقائياً** خلال {CLOSE_DAYS - STALE_DAYS} يوماً إضافية بلا نشاط.\n\n"
            "---\n"
            "*هذا التعليق أُنشئ تلقائياً بواسطة [Stale Issue Handler](../../actions/workflows/stale-issue-handler.yml)*"
        )}
    )


def close_issue(issue_number: int):
    requests.patch(
        f"{API}/issues/{issue_number}",
        headers=HEADERS,
        json={"state": "closed", "state_reason": "not_planned"}
    )
    requests.post(
        f"{API}/issues/{issue_number}/comments",
        headers=HEADERS,
        json={"body": (
            "## 🔒 إغلاق تلقائي\n\n"
            f"تم إغلاق هذه الـ Issue تلقائياً بعد **{CLOSE_DAYS} يوماً** بلا نشاط.\n\n"
            "يمكن إعادة فتحها في أي وقت إن كانت لا تزال ذات صلة.\n\n"
            "---\n"
            "*هذا الإجراء تم تلقائياً بواسطة [Stale Issue Handler](../../actions/workflows/stale-issue-handler.yml)*"
        )}
    )


if __name__ == "__main__":
    print("🧹 فحص Issues الراكدة...")
    ensure_stale_label()
    issues = get_open_issues()
    print(f"📋 عدد Issues المفتوحة: {len(issues)}")

    stale_count = 0
    closed_count = 0

    for issue in issues:
        number = issue["number"]
        updated = issue.get("updated_at", issue.get("created_at", ""))
        age = days_since(updated)
        has_stale = is_stale_label_present(issue)

        if age >= CLOSE_DAYS and has_stale:
            print(f"  🔒 إغلاق Issue #{number} ({age} يوماً بلا نشاط)")
            close_issue(number)
            closed_count += 1
        elif age >= STALE_DAYS and not has_stale:
            print(f"  ⚠️ تمييز Issue #{number} كراكدة ({age} يوماً بلا نشاط)")
            mark_stale(number)
            stale_count += 1

    print(f"✅ النتائج: {stale_count} Issue مُميّزة كراكدة، {closed_count} Issue مُغلقة")
