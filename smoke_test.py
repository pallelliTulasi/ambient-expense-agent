"""Smoke-test: send a £150 expense to the running playground and print the result."""
import json
import urllib.request

BASE = "http://127.0.0.1:8000"

# 1. Create session
req = urllib.request.Request(
    f"{BASE}/apps/expense_agent/users/test_user/sessions",
    data=b"{}",
    method="POST",
    headers={"Content-Type": "application/json"},
)
session = json.loads(urllib.request.urlopen(req).read())
sid = session["id"]
print(f"Session created: {sid}")

# 2. Send the test expense as a plain JSON string (parse_event reads it from text)
expense = {
    "amount": 150.0,
    "submitter": "alice@company.com",
    "category": "software",
    "description": "IDE License",
    "date": "2026-06-06",
}
body = json.dumps({
    "appName": "expense_agent",
    "userId": "test_user",
    "sessionId": sid,
    "newMessage": {
        "parts": [{"text": json.dumps(expense)}],
        "role": "user",
    },
    "streaming": False,
})
req2 = urllib.request.Request(
    f"{BASE}/run",
    data=body.encode(),
    method="POST",
    headers={"Content-Type": "application/json"},
)
resp = json.loads(urllib.request.urlopen(req2, timeout=90).read())
print(f"Events received: {len(resp)}")
for ev in resp:
    author = ev.get("author", "?")
    content = ev.get("content") or {}
    for part in content.get("parts", []):
        txt = part.get("text", "")
        if txt:
            print(f"  [{author}]  {txt[:120]}")
