"""وكيل ذكي حقيقي — يستخدم Groq API للإجابة على محتوى الـ Issue"""
import os
import requests
import json

TOKEN = os.environ["GITHUB_TOKEN"]
GROQ_API_KEY = os.environ["GROQ_API_KEY"]
REPO = os.environ["REPO"]
ISSUE_NUMBER = int(os.environ["ISSUE_NUMBER"])
TITLE = os.environ.get("ISSUE_TITLE", "")
BODY = os.environ.get("ISSUE_BODY", "") or ""

GH_HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28"
}
API = f"https://api.github.com/repos/{REPO}"


def ask_groq(issue_title: str, issue_body: str) -> dict:
    """يسأل Groq للحصول على: تصنيف + إجابة ذكية للـ Issue"""
    system_prompt = """أنت وكيل ذكي متخصص في تحليل GitHub Issues والإجابة عليها.
مهمتك هي:
1. فهم محتوى الـ Issue بعمق
2. تصنيفها (bug / enhancement / question / documentation / security / performance / testing)
3. تحديد الأولوية (high / medium / low)
4. الإجابة على أي سؤال أو مهمة بشكل كامل ودقيق
5. إذا كان السؤال رياضياً، احسبه وأعطِ النتيجة
6. إذا كان طلب كود، اكتب الكود كاملاً
7. إذا كان bug، اطلب معلومات محددة

أجب دائماً بـ JSON بهذا الشكل:
{
  "labels": ["label1", "label2"],
  "priority": "high|medium|low",
  "response": "الإجابة الكاملة هنا بالعربية أو الإنجليزية حسب لغة السؤال"
}"""

    user_message = f"Issue Title: {issue_title}\n\nIssue Body:\n{issue_body}"

    payload = {
        "model": "llama-3.3-70b-versatile",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message}
        ],
        "temperature": 0.3,
        "max_tokens": 1024,
        "response_format": {"type": "json_object"}
    }

    resp = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json"
        },
        json=payload,
        timeout=30
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    return json.loads(content)


def ensure_labels_exist(labels: list):
    LABEL_COLORS = {
        "bug": "d73a4a", "enhancement": "a2eeef", "documentation": "0075ca",
        "question": "d876e3", "security": "e11d48", "performance": "f97316",
        "testing": "6366f1", "needs-triage": "ededed",
        "priority: high": "b91c1c", "priority: medium": "d97706", "priority: low": "16a34a"
    }
    existing = requests.get(f"{API}/labels", headers=GH_HEADERS).json()
    existing_names = [l["name"] for l in existing if isinstance(l, dict)]
    for label in labels:
        if label not in existing_names:
            color = LABEL_COLORS.get(label, "ededed")
            requests.post(f"{API}/labels", headers=GH_HEADERS,
                          json={"name": label, "color": color})


def add_labels(labels: list):
    requests.post(f"{API}/issues/{ISSUE_NUMBER}/labels",
                  headers=GH_HEADERS, json={"labels": labels})


def post_comment(body: str):
    requests.post(f"{API}/issues/{ISSUE_NUMBER}/comments",
                  headers=GH_HEADERS, json={"body": body})


def build_comment(groq_result: dict) -> str:
    labels = groq_result.get("labels", [])
    priority = groq_result.get("priority", "medium")
    response = groq_result.get("response", "تم تحليل الـ Issue.")
    label_list = ", ".join(f"`{l}`" for l in labels)
    return (
        f"## 🤖 وكيل الذكاء الاصطناعي — Groq AI Agent\n\n"
        f"**التصنيف:** {label_list} | **الأولوية:** `priority: {priority}`\n\n"
        f"---\n\n"
        f"{response}\n\n"
        f"---\n"
        f"*تم توليد هذا الرد تلقائياً بواسطة [Groq LLaMA-3.3-70B](https://groq.com) عبر [Auto Triage Agent](../../actions/workflows/auto-triage-issues.yml)*"
    )


if __name__ == "__main__":
    print(f"🔍 تحليل Issue #{ISSUE_NUMBER}: {TITLE}")
    print("🧠 جارٍ استشارة Groq AI...")
    result = ask_groq(TITLE, BODY)
    print(f"📌 النتيجة: {json.dumps(result, ensure_ascii=False, indent=2)}")
    labels = result.get("labels", ["needs-triage"])
    priority = result.get("priority", "medium")
    all_labels = labels + [f"priority: {priority}"]
    ensure_labels_exist(all_labels)
    add_labels(all_labels)
    comment = build_comment(result)
    post_comment(comment)
    print(f"✅ تم معالجة Issue #{ISSUE_NUMBER} بنجاح بواسطة Groq AI")
