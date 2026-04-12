"""وكيل مراجعة Pull Requests — يحلل الـ diff ويضيف تعليق تقييمي"""
import os
import re
import requests

TOKEN = os.environ["GITHUB_TOKEN"]
REPO = os.environ["REPO"]
PR_NUMBER = int(os.environ["PR_NUMBER"])
PR_TITLE = os.environ.get("PR_TITLE", "")
PR_BODY = os.environ.get("PR_BODY", "") or ""
BASE_SHA = os.environ.get("BASE_SHA", "")
HEAD_SHA = os.environ.get("HEAD_SHA", "")

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28"
}

API = f"https://api.github.com/repos/{REPO}"


def get_pr_files() -> list[dict]:
    resp = requests.get(f"{API}/pulls/{PR_NUMBER}/files", headers=HEADERS)
    return resp.json() if resp.ok else []


def analyze_files(files: list[dict]) -> dict:
    """تحليل الملفات المعدّلة واستخراج إحصاءات ومشاكل محتملة"""
    stats = {
        "total_files": len(files),
        "additions": sum(f.get("additions", 0) for f in files),
        "deletions": sum(f.get("deletions", 0) for f in files),
        "file_types": {},
        "issues": [],
        "warnings": [],
        "suggestions": []
    }

    for f in files:
        filename = f.get("filename", "")
        patch = f.get("patch", "") or ""
        ext = filename.rsplit(".", 1)[-1] if "." in filename else "other"
        stats["file_types"][ext] = stats["file_types"].get(ext, 0) + 1

        # كشف أنماط إشكالية في الكود
        added_lines = [l[1:] for l in patch.split("\n") if l.startswith("+") and not l.startswith("++")]
        all_added = "\n".join(added_lines).lower()

        if re.search(r'(password|secret|api_key|token|private_key)\s*=\s*["\'][^"\']{4,}', all_added, re.I):
            stats["issues"].append(f"🚨 **أمان**: يبدو أن `{filename}` يحتوي على بيانات حساسة مُدمجة في الكود!")

        if "print(" in all_added and ext == "py":
            stats["warnings"].append(f"⚠️ `{filename}`: يحتوي على `print()` — فكّر في استخدام `logging` بدلاً منه.")

        if "todo" in all_added or "fixme" in all_added:
            stats["warnings"].append(f"📝 `{filename}`: يحتوي على تعليقات TODO/FIXME لم تُعالج.")

        if len(added_lines) > 300:
            stats["warnings"].append(f"📏 `{filename}`: أُضيف {len(added_lines)} سطراً دفعة واحدة — فكّر في تقسيم الـ PR.")

        if ext == "py" and not any("def test_" in l or "def test" in l for l in added_lines):
            if any("def " in l for l in added_lines):
                stats["suggestions"].append(f"🧪 `{filename}`: تم إضافة دوال جديدة — هل تحتاج اختبارات (unit tests)؟")

    return stats


def get_pr_size_label(additions: int, deletions: int) -> str:
    total = additions + deletions
    if total < 10:   return "XS"
    if total < 50:   return "S"
    if total < 200:  return "M"
    if total < 500:  return "L"
    return "XL"


def build_review_comment(stats: dict) -> str:
    size = get_pr_size_label(stats["additions"], stats["deletions"])
    file_types_str = ", ".join(f"`{k}` ({v})" for k, v in stats["file_types"].items())

    issues_section = ""
    if stats["issues"]:
        issues_section = "\n### 🚨 مشاكل حرجة تتطلب إصلاحاً فورياً\n" + "\n".join(stats["issues"]) + "\n"

    warnings_section = ""
    if stats["warnings"]:
        warnings_section = "\n### ⚠️ تحذيرات\n" + "\n".join(stats["warnings"]) + "\n"

    suggestions_section = ""
    if stats["suggestions"]:
        suggestions_section = "\n### 💡 اقتراحات للتحسين\n" + "\n".join(stats["suggestions"]) + "\n"

    verdict = "✅ يبدو هذا الـ PR جيداً ويمكن مراجعته بشرياً."
    if stats["issues"]:
        verdict = "❌ يحتوي هذا الـ PR على مشاكل حرجة تتطلب معالجة قبل الدمج."
    elif stats["warnings"]:
        verdict = "🟡 يحتوي هذا الـ PR على تحذيرات — يُنصح بمراجعتها قبل الدمج."

    return (
        f"## 🤖 تقرير وكيل مراجعة الكود\n\n"
        f"### 📊 إحصاءات التغييرات\n"
        f"| المعيار | القيمة |\n"
        f"|---------|--------|\n"
        f"| حجم الـ PR | **{size}** |\n"
        f"| الملفات المعدّلة | {stats['total_files']} |\n"
        f"| الأسطر المضافة | +{stats['additions']} |\n"
        f"| الأسطر المحذوفة | -{stats['deletions']} |\n"
        f"| أنواع الملفات | {file_types_str or 'غير محدد'} |\n"
        f"{issues_section}"
        f"{warnings_section}"
        f"{suggestions_section}"
        f"\n### 🏁 الحكم النهائي\n{verdict}\n\n"
        f"---\n"
        f"*هذا التقرير أُنشئ تلقائياً بواسطة [PR Review Agent](../../actions/workflows/pr-review-agent.yml)*"
    )


def post_comment(body: str):
    requests.post(
        f"{API}/issues/{PR_NUMBER}/comments",
        headers=HEADERS,
        json={"body": body}
    )


if __name__ == "__main__":
    print(f"🔍 مراجعة PR #{PR_NUMBER}: {PR_TITLE}")
    files = get_pr_files()
    print(f"📁 عدد الملفات: {len(files)}")
    stats = analyze_files(files)
    comment = build_review_comment(stats)
    post_comment(comment)
    print(f"✅ تم إنشاء تقرير مراجعة PR #{PR_NUMBER}")
