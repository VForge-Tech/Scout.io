"""What scripts/drill.sh does as a user. Only the standard library, no real data."""

import json
import os
import secrets
import ssl
import sys
import time
import urllib.error
import urllib.request

BASE = os.getenv("DRILL_API", "https://localhost:8443") + "/api/v1"
FACT = "The warranty of the blue kettle lasts 37 months."
_TLS = ssl.create_default_context()
_TLS.check_hostname = False  # the certificate was made a minute ago
_TLS.verify_mode = ssl.CERT_NONE


def call(method, path, body=None, token=None, raw=None, content_type="application/json"):
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data, method=method)
    request.add_header("Content-Type", content_type)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=60, context=_TLS) as response:
            text = response.read()
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{method} {path}: {error.code} {error.read()[:500]!r}") from error
    return json.loads(text) if text else None


def add_source(account, kind, uri):
    path = f"/chatbots/{account['bot']}/knowledge-sources"
    source = call("POST", path, {"source_type": kind, "uri": uri}, account["token"])["id"]
    call("POST", f"{path}/{source}/sync", {}, account["token"])
    for _ in range(90):
        state = call("GET", f"{path}/{source}", token=account["token"])
        if state["sync_status"] == "completed":
            return
        if state["sync_status"] == "failed":
            break
        time.sleep(1)
    raise SystemExit(f"The source was not indexed: {state}")


def create(file):
    account = {
        "email": f"drill-{secrets.token_hex(4)}@example.com",
        "password": secrets.token_urlsafe(16),
    }
    account["token"] = call("POST", "/auth/register", account)["access_token"]
    account["bot"] = call("POST", "/chatbots", {"name": "Kettles"}, account["token"])["id"]
    add_source(account, "text", FACT)
    line = "--x\r\n"
    form = (
        f'{line}Content-Disposition: form-data; name="file"; filename="a.txt"\r\n'
        f"Content-Type: text/plain\r\n\r\nKettles are sent on Tuesdays.\r\n--x--\r\n"
    )
    uploaded = call(
        "POST",
        f"/uploads/{account['bot']}",
        token=account["token"],
        raw=form.encode(),
        content_type="multipart/form-data; boundary=x",
    )
    add_source(account, "file", uploaded["url"])
    visitor = call("POST", "/widget/sessions", {"chatbot_id": account["bot"]})
    assert call("POST", "/widget/messages", {"content": "Warranty?"}, visitor["token"])["reply"]
    with open(file, "w", encoding="utf-8") as out:
        json.dump(account, out)


def sign_in(account):
    account["token"] = call(
        "POST", "/auth/login", {"email": account["email"], "password": account["password"]}
    )["access_token"]


def later(account):
    """A change after the backup, which a restore has to lose."""
    call("PUT", f"/chatbots/{account['bot']}", {"name": "After the backup"}, account["token"])


def restored(account):
    sign_in(account)
    names = [bot["name"] for bot in call("GET", "/chatbots", token=account["token"])]
    assert names == ["Kettles"], names
    found = call(
        "GET", f"/debug/retrieve?query=warranty&chatbot_id={account['bot']}", token=account["token"]
    )
    assert FACT in json.dumps(found), found


def steady(account):
    """One copy was just killed. Nothing can save what it was doing, but only that."""
    token = account["token"]
    failed, slowest = [], 0.0
    for _ in range(100):
        started = time.monotonic()
        try:
            call("GET", "/chatbots", token=token)
        except SystemExit as error:
            failed.append(str(error)[:80])
        slowest = max(slowest, time.monotonic() - started)
    print(f"{len(failed)} of 100 failed, slowest {slowest:.1f} s")
    if len(failed) > 1 or slowest > 5:
        raise SystemExit("\n".join(failed) or "too slow")


if __name__ == "__main__":
    what, where = sys.argv[1:]
    if what == "create":
        create(where)
    else:
        with open(where, encoding="utf-8") as saved:
            {"later": later, "restored": restored, "steady": steady}[what](json.load(saved))
    print(f"{what}: ok")
