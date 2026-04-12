"""وكيل التقرير الأسبوعي — يحلل حالة المستودع ويفتح Issue بالتقرير"""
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


def get_issues_stats() -> dict:
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()

    # Issues مفتوحة
    open_issues = requests.get(
        f"{API}/issues",
        headers=HEADERS,
        params={"state": "open", "per_page": 100}
    ).json()
    open_count = len([i for i in open_issues if "pull_request" not in i])

    # Issues أُغلقت هذا الأسبوع
    closed_issues = requests.get(
        f"{API}/issues",
        headers=HEADERS,
        params={"state": "closed", "since": since, "per_page": 100}
    ).json()
    closed_count = len([i for i in closed_issues if "pull_request" not in i])

    # Issues فُتحت هذا الأسبوع
    new_count = len([i for i in open_issues
                     if "pull_request" not in i
                     and i.get("created_at", "") >= since])

    return {"open": open_count, "closed_this_week": closed_count, "new_this_week": new_count}


def get_pr_stats() -> dict:
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()

    open_prs = requests.get(
        f"{API}/pulls",
        headers=HEADERS,
        params={"state": "open", "per_page": 100}
    ).json()

    closed_prs = requests.get(
        f"{API}/pulls",
        headers=HEADERS,
        params={"state": "closed", "per_page": 100}
    ).json()

    merged_this_week = [
        p for p in closed_prs
        if p.get("merged_at") and p["merged_at"] >= since
    ]

    return {
        "open": len(open_prs) if isinstance(open_prs, list) else 0,
        "merged_this_week": len(merged_this_week)
    }


def get_commits_stats() -> dict:
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    commits = requests.get(
        f"{API}/commits",
        headers=HEADERS,
        params={"since": since, "per_page": 100}
    ).json()

    if not isinstance(commits, list):
        return {"count": 0, "authors": []}

    authors = list(set(
        c["commit"]["author"]["name"]
        for c in commits
        if c.get("commit", {}).get("author", {}).get("name")
    ))
    return {"count": len(commits), "authors": authors}


def get_top_labels() -> list[str]:
    issues = requests.get(
        f"{API}/issues",
        headers=HEADERS,
        params={"state": "open", "per_page": 100}
    ).json()

    label_counts = {}
    for issue in issues:
        if "pull_request" in issue:
            continue
        for label in issue.get("labels", []):
            name = label.get("name", "")
            label_counts[name] = label_counts.get(name, 0) + 1

    sorted_labels = sorted(label_counts.items(), key=lambda x: x[1], reverse=True)
    return [f"`{name}` ({count})" for name, count in sorted_labels[:5]]


def build_report(issues: dict, prs: dict, commits: dict, labels: list[str]) -> tuple[str, str]:
    week_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    title = f"📊 تقرير صحة المستودع الأسبوعي — {week_str}"

    authors_str = ", ".join(commits["authors"]) if commits["authors"] else "لا يوجد"
    labels_str = "\n".join(f"  - {l}" for l in labels) if labels else "  - لا توجد تسميات"

    health_score = 100
    health_notes = []

    if issues["open"] > 20:
        health_score -= 20
        health_notes.append("⚠️ عدد الـ Issues المفتوحة مرتفع (أكثر من 20)")
    if prs["open"] > 5:
        health_score -= 15
        health_notes.append("⚠️ عدد الـ PRs المفتوحة مرتفع (أكثر من 5)")
    if commits["count"] == 0:
        health_score -= 30
        health_notes.append("⚠️ لا توجد commits هذا الأسبوع — هل المشروع نشط؟")
    if issues["closed_this_week"] > issues["new_this_week"]:
        health_notes.append("✅ معدل إغلاق Issues أعلى من معدل فتحها — إيجابي!")

    health_emoji = "🟢" if health_score >= 80 else ("🟡" if health_score >= 50 else "🔴")
    notes_str = "\n".join(f"  - {n}" for n in health_notes) if health_notes else "  - لا ملاحظات خاصة"

    body = (
        f"# 📊 تقرير صحة المستودع الأسبوعي\n"
        f"**التاريخ:** {week_str}\n"
        f"**درجة الصحة:** {health_emoji} {health_score}/100\n\n"
        f"---\n\n"
        f"## 🐛 Issues\n"
        f"| المعيار | العدد |\n"
        f"|---------|-------|\n"
        f"| Issues مفتوحة حالياً | {issues['open']} |\n"
        f"| Issues جديدة هذا الأسبوع | {issues['new_this_week']} |\n"
        f"| Issues أُغلقت هذا الأسبوع | {issues['closed_this_week']} |\n\n"
        f"## 🔀 Pull Requests\n"
        f"| المعيار | العدد |\n"
        f"|---------|-------|\n"
        f"| PRs مفتوحة حالياً | {prs['open']} |\n"
        f"| PRs مُدمجة هذا الأسبوع | {prs['merged_this_week']} |\n\n"
        f"## 📝 Commits\n"
        f"- **عدد الـ commits هذا الأسبوع:** {commits['count']}\n"
        f"- **المساهمون:** {authors_str}\n\n"
        f"## 🏷️ أكثر التسميات استخداماً\n"
        f"{labels_str}\n\n"
        f"## 📋 ملاحظات الصحة\n"
        f"{notes_str}\n\n"
        f"---\n"
        f"*هذا التقرير أُنشئ تلقائياً بواسطة [Weekly Health Report Agent](../../actions/workflows/weekly-health-report.yml)*"
    )
    return title, body


def create_issue(title: str, body: str):
    requests.post(
        f"{API}/issues",
        headers=HEADERS,
        json={
            "title": title,
            "body": body,
            "labels": ["report", "automated"]
        }
    )


if __name__ == "__main__":
    print("📊 جمع إحصاءات المستودع...")
    issues = get_issues_stats()
    prs = get_pr_stats()
    commits = get_commits_stats()
    labels = get_top_labels()
    title, body = build_report(issues, prs, commits, labels)
    print(f"📝 إنشاء Issue: {title}")
    create_issue(title, body)
    print("✅ تم إنشاء التقرير الأسبوعي")
