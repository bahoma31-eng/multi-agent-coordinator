"""
وكيل Groq AI — يستجيب عند فتح Issue جديدة أو عند إضافة Comment جديدة
"""
import os
import requests
import json

# متغيرات البيئة
TOKEN         = os.environ["GITHUB_TOKEN"]
GROQ_API_KEY  = os.environ["GROQ_API_KEY"]
REPO          = os.environ["REPO"]
EVENT_NAME    = os.environ.get("EVENT_NAME", "issues")
ISSUE_NUMBER  = int(os.environ["ISSUE_NUMBER"])
ISSUE_TITLE   = os.environ.get("ISSUE_TITLE", "")
ISSUE_BODY    = os.environ.get("ISSUE_BODY", "") or ""
COMMENT_BODY  = os.environ.get("COMMENT_BODY", "") or ""

GH_HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28"
}
API = f"https://api.github.com/repos/{REPO}"

IS_COMMENT = EVENT_NAME == "issue_comment"


def ask_groq(prompt_content: str, context: str = "") -> dict:
    """يستدعي Groq LLaMA ويعيد نتيجة JSON"""
    system_prompt = """أنت وكيل ذكي متخصص في GitHub Issues.
مهامك:
- فهم السؤال أو الطلب بدقة
- إذا كان سؤالاً رياضياً: احسبه وأعط النتيجة مع شرح الخطوات
- إذا كان طلب كود: اكتب الكود كاملاً
- إذا كان bug: اطلب خطوات الإعادة
- أجب بنفس لغة السؤال (عربي/إنجليزي)

أجب دائماً بـ JSON:
{
  "labels": ["label1"],
  "priority": "high|medium|low",
  "response": "الإجابة الكاملة"
}"""

    if context:
        user_msg = f"Issue Context:\n{context}\n\nNew Comment:\n{prompt_content}"
    else:
        user_msg = f"Issue Title: {ISSUE_TITLE}\n\nIssue Body:\n{prompt_content}"

    payload = {
        "model": "llama-3.3-70b-versatile",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user",   "content": user_msg}
        ],
        "temperature": 0.3,
        "max_tokens": 1024,
        "response_format": {"type": "json_object"}
    }

    resp = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
        json=payload,
        timeout=30
    )
    resp.raise_for_status()
    return json.loads(resp.json()["choices"][0]["message"]["content"])


def ensure_labels_exist(labels: list):
    COLORS = {
        "bug": "d73a4a", "enhancement": "a2eeef", "documentation": "0075ca",
        "question": "d876e3", "security": "e11d48", "performance": "f97316",
        "testing": "6366f1", "math": "0ea5e9", "needs-triage": "ededed",
        "priority: high": "b91c1c", "priority: medium": "d97706", "priority: low": "16a34a"
    }
    existing = [l["name"] for l in requests.get(f"{API}/labels", headers=GH_HEADERS).json() if isinstance(l, dict)]
    for label in labels:
        if label not in existing:
            requests.post(f"{API}/labels", headers=GH_HEADERS,
                          json={"name": label, "color": COLORS.get(label, "ededed")})


def add_labels(labels: list):
    requests.post(f"{API}/issues/{ISSUE_NUMBER}/labels", headers=GH_HEADERS, json={"labels": labels})


def post_comment(body: str):
    requests.post(f"{API}/issues/{ISSUE_NUMBER}/comments", headers=GH_HEADERS, json={"body": body})


def build_reply(result: dict, is_comment: bool) -> str:
    labels    = result.get("labels", [])
    priority  = result.get("priority", "medium")
    response  = result.get("response", "")
    label_str = ", ".join(f"`{l}`" for l in labels)
    mode_tag  = "💬 رد على كومنت" if is_comment else "📄 تحليل Issue"

    return (
        f"## 🤖 وكيل Groq AI — {mode_tag}\n\n"
        f"**التصنيف:** {label_str} | **الأولوية:** `priority: {priority}`\n\n"
        f"---\n\n"
        f"{response}\n\n"
        f"---\n"
        f"*تم توليد هذا الرد تلقائياً بواسطة [Groq LLaMA-3.3-70B](https://groq.com)*"
    )


if __name__ == "__main__":
    if IS_COMMENT:
        print(f"💬 كومنت جديد في Issue #{ISSUE_NUMBER} — جارٍ استشارة Groq AI...")
        context = f"Issue Title: {ISSUE_TITLE}\nIssue Body: {ISSUE_BODY}"
        result  = ask_groq(COMMENT_BODY, context=context)
    else:
        print(f"📄 Issue جديدة #{ISSUE_NUMBER}: {ISSUE_TITLE} — جارٍ استشارة Groq AI...")
        result  = ask_groq(ISSUE_BODY)
        # أضف التسميات فقط عند فتح Issue جديدة
        labels   = result.get("labels", ["needs-triage"])
        priority = result.get("priority", "medium")
        all_labels = labels + [f"priority: {priority}"]
        ensure_labels_exist(all_labels)
        add_labels(all_labels)
        print(f"📌 تسميات مضافة: {all_labels}")

    comment = build_reply(result, IS_COMMENT)
    post_comment(comment)
    print(f"✅ انتهى الوكيل بنجاح")
