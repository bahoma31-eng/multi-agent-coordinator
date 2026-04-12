"""وكيل فرز Issues تلقائياً — يحلل المحتوى ويضيف تسميات ويرد بتعليق"""
import os
import re
import requests
import json

TOKEN = os.environ["GITHUB_TOKEN"]
REPO = os.environ["REPO"]
ISSUE_NUMBER = int(os.environ["ISSUE_NUMBER"])
TITLE = os.environ.get("ISSUE_TITLE", "")
BODY = os.environ.get("ISSUE_BODY", "") or ""

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28"
}

API = f"https://api.github.com/repos/{REPO}"


def detect_labels(title: str, body: str) -> list[str]:
    """كشف التسميات المناسبة بناءً على محتوى الـ Issue"""
    text = (title + " " + body).lower()
    labels = []

    # كشف نوع Issue
    if any(k in text for k in ["bug", "error", "crash", "fail", "broken", "خطأ", "مشكلة"]):
        labels.append("bug")
    if any(k in text for k in ["feature", "add", "new", "enhance", "ميزة", "إضافة", "تحسين"]):
        labels.append("enhancement")
    if any(k in text for k in ["doc", "readme", "comment", "توثيق", "شرح"]):
        labels.append("documentation")
    if any(k in text for k in ["question", "how", "help", "سؤال", "كيف", "مساعدة"]):
        labels.append("question")
    if any(k in text for k in ["security", "vulnerability", "أمان", "ثغرة"]):
        labels.append("security")
    if any(k in text for k in ["performance", "slow", "optimize", "أداء", "بطيء"]):
        labels.append("performance")
    if any(k in text for k in ["test", "testing", "اختبار"]):
        labels.append("testing")

    # تسمية الأولوية
    if any(k in text for k in ["urgent", "critical", "asap", "عاجل", "حرج"]):
        labels.append("priority: high")
    elif any(k in text for k in ["minor", "small", "بسيط", "صغير"]):
        labels.append("priority: low")
    else:
        labels.append("priority: medium")

    return labels if labels else ["needs-triage"]


def ensure_labels_exist(labels: list[str]):
    """إنشاء التسميات إن لم تكن موجودة"""
    LABEL_COLORS = {
        "bug": "d73a4a",
        "enhancement": "a2eeef",
        "documentation": "0075ca",
        "question": "d876e3",
        "security": "e11d48",
        "performance": "f97316",
        "testing": "6366f1",
        "needs-triage": "ededed",
        "priority: high": "b91c1c",
        "priority: medium": "d97706",
        "priority: low": "16a34a",
    }
    existing = requests.get(f"{API}/labels", headers=HEADERS).json()
    existing_names = [l["name"] for l in existing if isinstance(l, dict)]

    for label in labels:
        if label not in existing_names:
            color = LABEL_COLORS.get(label, "ededed")
            requests.post(f"{API}/labels",
                          headers=HEADERS,
                          json={"name": label, "color": color})


def add_labels(labels: list[str]):
    requests.post(
        f"{API}/issues/{ISSUE_NUMBER}/labels",
        headers=HEADERS,
        json={"labels": labels}
    )


def post_comment(body: str):
    requests.post(
        f"{API}/issues/{ISSUE_NUMBER}/comments",
        headers=HEADERS,
        json={"body": body}
    )


def build_comment(labels: list[str]) -> str:
    label_list = "\n".join(f"- `{l}`" for l in labels)
    has_bug = "bug" in labels
    has_question = "question" in labels
    has_security = "security" in labels

    extra = ""
    if has_security:
        extra = "\n\n> ⚠️ **تنبيه أمني:** هذه المشكلة تبدو متعلقة بالأمان. يرجى عدم نشر تفاصيل حساسة علناً والتواصل مباشرة مع المسؤول."
    elif has_bug:
        extra = "\n\n**لمساعدتنا في إصلاح المشكلة، يرجى توفير:**\n- خطوات إعادة الإنتاج\n- النتيجة المتوقعة مقابل الفعلية\n- بيئة التشغيل (OS، Python version)"
    elif has_question:
        extra = "\n\n💡 تحقق من [الـ README](../../blob/main/README.md) أو الـ Issues السابقة قبل انتظار الرد."

    return (
        f"## 🤖 وكيل الفرز التلقائي\n\n"
        f"شكراً على فتح هذه الـ Issue! تم تحليل محتواها وإضافة التسميات التالية تلقائياً:\n\n"
        f"{label_list}\n"
        f"{extra}\n\n"
        f"---\n"
        f"*هذا التعليق أُنشئ تلقائياً بواسطة [Auto Triage Agent](../../actions/workflows/auto-triage-issues.yml)*"
    )


if __name__ == "__main__":
    print(f"🔍 تحليل Issue #{ISSUE_NUMBER}: {TITLE}")
    labels = detect_labels(TITLE, BODY)
    print(f"📌 التسميات المكتشفة: {labels}")
    ensure_labels_exist(labels)
    add_labels(labels)
    comment = build_comment(labels)
    post_comment(comment)
    print(f"✅ تم فرز Issue #{ISSUE_NUMBER} بنجاح")
