"""Tenant-supplied addresses must not reach anything inside our network."""

import io
import socket
import subprocess
import uuid
import zipfile

import httpx
import pytest

from app.core.config import get_settings
from app.core.knowledge.connectors.api_connector import APIConnector
from app.core.knowledge.connectors.base import ConnectorConfig
from app.core.knowledge.connectors.git_connector import GitConnector, clone
from app.core.knowledge.connectors.sql_connector import check_query, connection_options
from app.core.knowledge.documents import html_to_text
from app.core.net import OutboundError, fetch, resolve_public
from app.core.net.address import is_public
from app.models import KnowledgeSource
from app.tasks import embedding_tasks

PUBLIC = "93.184.215.14"


@pytest.fixture
def dns(monkeypatch):
    """Fake DNS: name -> list of answers, one per lookup (the last one repeats)."""
    records: dict[str, list[list[str]]] = {}
    lookups = []

    def getaddrinfo(host, port, *_, **__):
        lookups.append(host)
        try:
            answers = [[str(__import__("ipaddress").ip_address(host))]]
        except ValueError:
            if host not in records:
                raise socket.gaierror from None
            answers = records[host]
        addresses = answers.pop(0) if len(answers) > 1 else answers[0]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in addresses]

    monkeypatch.setattr("socket.getaddrinfo", getaddrinfo)
    records["site.test"] = [[PUBLIC]]
    records["other.test"] = [["8.8.8.8"]]
    records["inside.test"] = [["10.0.0.5"]]
    return type("Dns", (), {"records": records, "lookups": lookups})


@pytest.fixture
def web(monkeypatch):
    """Answers requests from a function and records them; nothing leaves the machine."""
    requests: list[httpx.Request] = []

    def install(answer):
        def handler(request):
            requests.append(request)
            return answer(request)

        monkeypatch.setattr("app.core.net.http._transport", lambda: httpx.MockTransport(handler))
        return requests

    return install


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1",
        "0.0.0.0", "224.0.0.1", "255.255.255.255", "240.0.0.1", "::1", "::", "fc00::1", "fe80::1",
        "fe80::1%eth0", "ff02::1", "::ffff:127.0.0.1", "::ffff:169.254.169.254",
        "64:ff9b::a9fe:a9fe", "2002:7f00:1::", "fd00:ec2::254",
    ],
)  # fmt: skip
def test_internal_addresses_are_not_public(address):
    assert is_public(address) is False


@pytest.mark.parametrize("address", [PUBLIC, "8.8.8.8", "2606:4700::1111", "64:ff9b::808:808"])
def test_public_addresses(address):
    assert is_public(address) is True


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/metrics",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://inside.test/",
        "http://site.test@inside.test/",
        "http://unknown.test/",
        "file:///etc/passwd",
        "gopher://site.test/",
        "ftp://site.test/",
        "//site.test/",
        "http://",
        "text",
    ],
)
def test_refused_urls_send_nothing(dns, web, url):
    requests = web(lambda r: httpx.Response(200))
    with pytest.raises(OutboundError):
        fetch(url)
    assert requests == []


def test_one_private_answer_among_public_ones_is_refused(dns):
    dns.records["mixed.test"] = [[PUBLIC, "10.0.0.5"]]
    with pytest.raises(OutboundError):
        resolve_public("mixed.test", 443)


def test_the_checked_address_is_the_one_used(dns, web):
    dns.records["rebind.test"] = [[PUBLIC], ["127.0.0.1"]]
    requests = web(lambda r: httpx.Response(200, text="ok"))
    assert fetch("https://rebind.test:8443/a?b=c").text == "ok"
    (sent,) = requests
    assert (sent.url.host, sent.url.port, sent.url.path) == (PUBLIC, 8443, "/a")
    assert sent.headers["Host"] == "rebind.test:8443"
    assert sent.extensions["sni_hostname"] == "rebind.test"
    assert dns.lookups == ["rebind.test"]


@pytest.mark.parametrize("location", ["http://inside.test/", "http://127.0.0.1/", "file:///etc"])
def test_redirects_are_checked(dns, web, location):
    requests = web(lambda r: httpx.Response(302, headers={"Location": location}))
    with pytest.raises(OutboundError):
        fetch("http://site.test/")
    assert len(requests) == 1


def test_credentials_do_not_follow_a_redirect_to_another_site(dns, web):
    def answer(request):
        if request.headers["Host"] == "site.test" and request.url.path == "/":
            return httpx.Response(302, headers={"Location": "/next", "Set-Cookie": "a=b"})
        if request.headers["Host"] == "site.test":
            return httpx.Response(307, headers={"Location": "http://other.test/"})
        return httpx.Response(200, text="done")

    requests = web(answer)
    fetch("http://site.test/", headers={"Authorization": "secret", "X-Token": "t"})
    assert [r.headers.get("Authorization") for r in requests] == ["secret", "secret", None]
    assert "X-Token" not in requests[-1].headers and "Cookie" not in requests[-1].headers


def test_redirect_loops_and_large_answers_end(dns, web):
    web(lambda r: httpx.Response(302, headers={"Location": "/"}))
    with pytest.raises(OutboundError, match="redirects"):
        fetch("http://site.test/")
    web(lambda r: httpx.Response(200, content=(b"x" * 1024 * 1024 for _ in range(11))))
    with pytest.raises(OutboundError, match="larger"):
        fetch("http://site.test/")


def test_a_listed_internal_host_is_allowed(dns, web, monkeypatch):
    monkeypatch.setattr(get_settings(), "outbound_allow_private_hosts", ["inside.test"])
    web(lambda r: httpx.Response(200, text="wiki"))
    assert fetch("http://inside.test/").text == "wiki"
    with pytest.raises(OutboundError):
        fetch("http://10.0.0.5/")


@pytest.mark.parametrize(
    "uri",
    [
        "sqlite:////etc/passwd",
        "postgresql:///db",
        "postgresql://u:p@inside.test/db",
        "postgresql://u:p@/db?host=/var/run/postgresql",
        "mysql://u:p@127.0.0.1/db",
        "oracle://u:p@site.test/db",
        "nonsense",
        "postgresql://u:p@site.test:notaport/db",
    ],
)
def test_sql_addresses_that_are_refused(dns, uri):
    with pytest.raises(OutboundError):
        connection_options(uri)


def test_sql_options_are_ours(dns):
    url, options = connection_options(
        "postgresql+asyncpg://u:p@site.test/db?hostaddr=10.0.0.5&sslmode=require&service=x"
    )
    assert url.drivername == "postgresql+psycopg2" and dict(url.query) == {}
    assert options["hostaddr"] == PUBLIC and options["sslmode"] == "require"
    url, _ = connection_options("mysql://u:p@site.test/db?unix_socket=/tmp/x&local_infile=1")
    assert (url.host, dict(url.query)) == (PUBLIC, {})


@pytest.mark.parametrize("query", ["", "DELETE FROM a", "SELECT 1; DROP TABLE a", "selection", "COPY a TO '/x'"])
def test_sql_statements_that_are_refused(query):
    with pytest.raises(OutboundError):
        check_query(query)


def test_sql_statement_is_kept(dns):
    assert check_query(" with x as (select 1) select * from x; ") == "with x as (select 1) select * from x"


def _config(uri, **config):
    return ConnectorConfig(uuid.uuid4(), uuid.uuid4(), None, "x", uri=uri, config=config)


@pytest.mark.parametrize(
    "uri", ["file:///srv/repo", "ssh://git@site.test/r", "/srv/repo", "ext::sh -c id", "https://inside.test/r.git"]
)
def test_git_addresses_that_are_refused(dns, monkeypatch, uri):
    monkeypatch.setattr("subprocess.run", lambda *a, **k: pytest.fail("git was started"))
    with pytest.raises(OutboundError):
        GitConnector().sync(_config(uri))


@pytest.mark.parametrize("branch", ["--upload-pack=id", "a b", "$(id)", ""])
def test_git_branch_names_that_are_refused(tmp_path, branch):
    with pytest.raises(OutboundError, match="branch"):
        clone("https://site.test/r.git", branch, str(tmp_path), [])


def test_git_reads_files_and_does_not_follow_links(tmp_path, monkeypatch):
    repo, secret = tmp_path / "repo", tmp_path / "secret.md"
    secret.write_text("top secret")
    repo.mkdir()

    def git(*args, **kw):
        base = ["git", "-c", "user.name=t", "-c", "user.email=t@t.test", "-C", str(repo)]
        return subprocess.run([*base, *args], check=True, capture_output=True, text=True, **kw).stdout

    git("init", "-q", "-b", "main")
    (repo / "readme.md").write_text("hello")
    (repo / "image.png").write_text("binary")
    git("add", ".")
    blob = git("hash-object", "-w", "--stdin", input=str(secret)).strip()
    git("update-index", "--add", "--cacheinfo", f"120000,{blob},link.md")
    git("commit", "-q", "-m", "x")

    monkeypatch.setattr(
        "app.core.knowledge.connectors.git_connector._https_options",
        lambda uri: ["-c", "protocol.file.allow=always"],
    )
    texts = [body for body, _ in GitConnector().sync(_config(repo.as_uri()))]
    assert "readme.md\nhello" in texts
    assert "top secret" not in str(texts) and "binary" not in str(texts)


def test_api_connector(dns, web):
    requests = web(lambda r: httpx.Response(200, json=[{"a": 1}, {"a": 2}]))
    chunks = APIConnector().sync(_config("https://site.test/x", headers={"Host": "evil", "X-A": "1"}))
    assert [body for body, _ in chunks] == ["{'a': 1}", "{'a': 2}"]
    assert (requests[0].headers["Host"], requests[0].headers["X-A"]) == ("site.test", "1")


def test_html_to_text():
    html = "<head><title>t</title></head><body><script>x()</script><h1>Prices</h1><p>From&nbsp;5 &amp; up</p>"
    assert html_to_text(html) == "Prices\nFrom 5 & up"


def test_split_keeps_every_word():
    words = [str(i) for i in range(2345)]
    pieces = embedding_tasks._split(" ".join(words))
    assert {w for p in pieces for w in p.split()} == set(words)
    assert max(len(p.split()) for p in pieces) == 1000
    assert embedding_tasks._split("  ") == []


@pytest.fixture
def signed_in(client):
    body = {"email": "o@example.com", "password": "testpass123", "organization_name": "O"}
    token = client.post("/api/v1/auth/register", json=body).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    bot = client.post("/api/v1/chatbots", json={"name": "Bot"}, headers=headers).json()["id"]
    return headers, bot


def _source(client, signed_in, **body):
    headers, bot = signed_in
    r = client.post(f"/api/v1/chatbots/{bot}/knowledge-sources", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_a_refused_source_is_marked_failed_and_not_retried(client, db, signed_in, dns):
    source = _source(client, signed_in, source_type="url", uri="http://169.254.169.254/")
    result = embedding_tasks.process_knowledge_source.apply(args=[source]).get()
    assert result["status"] == "failed" and "public internet" in result["message"]
    assert db.query(KnowledgeSource).one().sync_status == "failed"


def _docx(text):
    data = io.BytesIO()
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{ns}"><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>',
        )
    return data.getvalue()


def _pdf(text):
    stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode()
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R"
        b"/Resources<</Font<</F1<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>>>>>",
        b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream),
    ]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (number, body)
    table = b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"xref\n0 5\n0000000000 65535 f \n%strailer<</Size 5/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (table, len(out))


@pytest.mark.parametrize(
    ("name", "content"),
    [("a.pdf", _pdf("Opening hours")), ("a.docx", _docx("Opening hours")), ("A.TXT", b"Opening hours")],
)
def test_an_uploaded_file_is_read(client, db, signed_in, tmp_path, monkeypatch, name, content):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    headers, bot = signed_in
    r = client.post(f"/api/v1/uploads/{bot}", files={"file": (name, content)}, headers=headers)
    assert r.status_code == 201, r.text
    _source(client, signed_in, source_type="pdf", uri=r.json()["url"])
    source = db.query(KnowledgeSource).one()
    assert [body for body, _ in embedding_tasks._parse_and_chunk(source)] == ["Opening hours"]

    source.organization_id = uuid.uuid4()
    with pytest.raises(OutboundError, match="belong"):
        embedding_tasks._parse_and_chunk(source)
    db.rollback()


def test_uploads_that_are_refused(client, signed_in, tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    headers, bot = signed_in

    def upload(target, name):
        return client.post(
            f"/api/v1/uploads/{target}", files={"file": (name, b"x")}, headers=headers
        ).status_code

    assert upload(bot, "run.exe") == 400
    assert upload(uuid.uuid4(), "a.txt") == 404
    assert upload("..%2f..", "a.txt") in (404, 422)
    assert list(tmp_path.rglob("*.*")) == []


@pytest.mark.parametrize("uri", ["/uploads/../secret.txt", "/uploads/{org}/../../secret.txt", "/uploads//etc/passwd"])
def test_upload_addresses_cannot_leave_the_folder(tmp_path, monkeypatch, uri):
    from app.core.knowledge.documents import read_upload

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    (tmp_path / "secret.txt").write_text("secret")
    org = uuid.uuid4()
    with pytest.raises(OutboundError, match="belong"):
        read_upload(uri.format(org=org), org)
