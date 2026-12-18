"""CareerPilot, MeetingMind, CodeLens, FlowForge, TripWeaver: offline tests (scripted LLM, fake network tools)."""

from __future__ import annotations

import asyncio
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.products.codelens import chunk_generic, chunk_python, imports_of, read_zip
from app.products.flowforge import FlowIn, check, render, safe_http, validate
from app.products.meetingmind import text_to_segments, windows
from app.rag.service import RAGService
from tests.conftest import FakeEmbedder, as_visitor
from tests.test_api import parse_sse

TAILOR = {"headline": "Backend AI engineer", "summary": "Builds RAG systems.", "cover_letter": "Dear team,\n\nHello.",
          "bullets": [{"original": "Built APIs", "rewritten": "Built FastAPI services", "why": "matches JD"}],
          "keywords_matched": ["Python"], "keywords_missing": ["Kubernetes"]}  # fmt: skip
QUESTIONS = {"questions": [{"id": 1, "text": "Explain RAG.", "kind": "technical"}, {"id": 2, "text": "A conflict?", "kind": "behavioral"},
                           {"id": 3, "text": "Kubernetes?", "kind": "gap"}]}  # fmt: skip
ASSESS = {
    "score": 2,
    "feedback": "Too vague.",
    "strengths": ["honest"],
    "improve": ["add metrics"],
    "follow_up": "Give one concrete example?",
}
ANALYSIS = {"title": "Sprint planning", "summary": "We planned the sprint.", "decisions": [{"text": "Ship v2 on Friday", "owner": "Asha"}],
            "action_items": [{"text": "Write release notes", "owner": "Ben", "due": "Thursday"}], "risks": ["QA capacity"],
            "topics": ["release"], "sentiment": "positive"}  # fmt: skip
TOUR = {"overview": "A tiny demo app.", "steps": [{"title": "Entry", "path": "app/main.py", "explanation": "Start here."},
        {"title": "Utils", "path": "app/utils.py", "explanation": "Helpers."}, {"title": "UI", "path": "web/index.ts", "explanation": "Front."}]}  # fmt: skip
PACK = {"purpose": "A tiny demo app.", "architecture": "main calls utils; the web client calls the API.",
        "areas": [{"name": "Backend", "what": "The app.", "paths": ["app/main.py", "app/ghost.py"]}],
        "run": ["make deploy"],
        "week": [{"day": 2, "goal": "Read the core", "tasks": [{"text": "Read slugify", "paths": ["app/utils.py"]}]},
                 {"day": 1, "goal": "Run it", "tasks": [{"text": "Open the entry point", "paths": ["app/main.py"]}], "checkpoint": "It runs"}],
        "faq": ["Where does slugify live?"]}  # fmt: skip


class ScriptedLLM:
    """Answers by recognising which product prompt it was given."""

    RULES = [
        ("resume writer", TAILOR), ("senior interviewer", QUESTIONS), ("interview coach", ASSESS),
        ("analyse meeting", ANALYSIS), ("onboarding tours", TOUR), ("onboarding pack", PACK),
        ("extract structured data", {"topic": "bill", "urgency": "high", "due_date": "15th", "amount": "1840"}),
    ]  # fmt: skip

    async def complete(self, system, messages, *, short=False):
        for needle, reply in self.RULES:
            if system and needle.lower() in system.lower():
                return json.dumps(reply)
        return "Answer citing [1]."

    async def stream(self, system, messages):
        yield await self.complete(system, messages)


def make_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("demo-abc/README.md", "# Demo\nA tiny demo app.")
        z.writestr("demo-abc/app/__init__.py", "")
        z.writestr(
            "demo-abc/app/main.py",
            "from app.utils import slugify\n\n\ndef create_app():\n    '''Build the app.'''\n    return slugify('Hello World')\n",
        )
        z.writestr(
            "demo-abc/app/utils.py",
            "import re\n\n\ndef slugify(text):\n    return re.sub(r'\\W+', '-', text).lower()\n",
        )
        z.writestr(
            "demo-abc/web/index.ts", "import { api } from './api'\nexport function boot() {\n  return api()\n}\n"
        )
        z.writestr("demo-abc/web/api.ts", "export const api = () => fetch('/x')\n")
        z.writestr("demo-abc/node_modules/x/index.js", "ignored")
        z.writestr("demo-abc/logo.png", b"\x89PNG\x00\x00binary")
    return buf.getvalue()


@pytest.fixture
def app_client(settings):
    llm = ScriptedLLM()
    app = create_app(
        settings, service_factory=lambda s: RAGService(s, llm_factory=lambda _: llm, embedder=FakeEmbedder())
    )
    with TestClient(app) as c:
        suite = app.state.suite

        async def fetch(owner, repo, ref):
            return make_zip()

        suite.code.fetcher = fetch
        yield as_visitor(c)


# ── CareerPilot ──────────────────────────────────────────────────────────
JD = "We need a senior Python engineer with FastAPI, RAG and Kubernetes experience to build AI products."


def test_career_tailor_interview_and_tracker(app_client):
    c = app_client
    assert "Python" in c.get("/api/career/resume").json()["text"]  # falls back to the knowledge-base resume
    out = c.post("/api/career/tailor", json={"jd": JD, "company": "Acme"}).json()
    assert out["keywords_missing"] == ["Kubernetes"] and out["bullets"][0]["rewritten"].startswith("Built")

    session = c.post("/api/career/interviews", json={"jd": JD, "gaps": ["Kubernetes"]}).json()
    assert [q["id"] for q in session["questions"]] == [1, 2, 3]
    r = c.post(
        f"/api/career/interviews/{session['id']}/answers", json={"question_id": 1, "answer": "It's retrieval."}
    ).json()
    assert r["assessment"]["score"] == 2 and r["follow_up"]["kind"] == "follow_up"
    ids = [q["id"] for q in r["session"]["questions"]]
    assert ids[:2] == [1, r["follow_up"]["id"]]  # follow-up inserted right after the weak answer
    follow = c.post(
        f"/api/career/interviews/{session['id']}/answers", json={"question_id": r["follow_up"]["id"], "answer": "x"}
    ).json()
    assert follow["follow_up"] is None  # never a follow-up to a follow-up
    assert follow["summary"] == {"answered": 2, "total": 4, "average": 2.0}
    assert c.delete(f"/api/career/interviews/{session['id']}").status_code == 204
    assert c.get(f"/api/career/interviews/{session['id']}").status_code == 404

    app_ = c.post("/api/career/applications", json={"company": "Acme", "role": "AI Engineer", "match_score": 72}).json()
    assert c.patch(f"/api/career/applications/{app_['id']}", json={"stage": "interview"}).json()["stage"] == "interview"
    assert c.patch(f"/api/career/applications/{app_['id']}", json={"stage": "hired!"}).status_code == 422
    assert (
        c.post("/api/career/applications", json={"company": "x", "role": "y", "url": "javascript:alert(1)"}).status_code
        == 422
    )
    assert c.delete(f"/api/career/applications/{app_['id']}").status_code == 204


# ── MeetingMind ──────────────────────────────────────────────────────────
TRANSCRIPT = "[00:00] Asha: Let's ship v2 on Friday.\n[00:42] Ben: I'll write the release notes by Thursday.\n[01:10] Asha: QA capacity is a risk."


def test_meeting_analysis_board_and_archive(app_client):
    c = app_client
    m = c.post("/api/meetings", json={"transcript": TRANSCRIPT}).json()
    assert m["title"] == "Sprint planning" and m["decisions"][0]["owner"] == "Asha" and "windows" not in m
    tasks = c.get("/api/meetings/tasks").json()
    assert tasks[0]["text"] == "Write release notes" and tasks[0]["status"] == "todo"
    assert c.patch(f"/api/meetings/tasks/{tasks[0]['id']}", json={"status": "done"}).json()["status"] == "done"
    ans = c.post("/api/meetings/ask", json={"question": "who writes the release notes?"}).json()
    assert ans["sources"] and ans["sources"][0]["meeting_title"] == "Sprint planning"
    full = c.get(f"/api/meetings/{m['id']}").json()
    assert full["segments"][1]["start"] == 42.0

    async def fake_whisper(audio, name):
        return [{"start": 0.0, "end": 3.0, "text": "Asha: let's ship on Friday."}]

    c.app.state.suite.meetings.transcriber = fake_whisper
    r = c.post(
        "/api/meetings/audio?title=Standup",
        content=b"\x1a\x45\xdf\xa3" + b"0" * 2000,
        headers={"Content-Type": "audio/webm"},
    )
    assert r.status_code == 201 and r.json()["source"] == "audio" and r.json()["title"] == "Standup"
    assert c.post("/api/meetings/audio", content=b"x" * 2000, headers={"Content-Type": "text/plain"}).status_code == 415
    assert c.delete(f"/api/meetings/{m['id']}").status_code == 204
    assert all(t["meeting_id"] != m["id"] for t in c.get("/api/meetings/tasks").json())


def test_lenient_llm_schemas_trim_instead_of_failing():
    from safarnama.service import Plan

    plan = Plan.model_validate(
        {"title": "t" * 300, "summary": "s", "days": [{"day": 1, "activities": [{"name": f"a{i}"} for i in range(12)]}]}
    )
    assert len(plan.title) == 120 and len(plan.days[0].activities) == 8


def test_meeting_helpers():
    segs = text_to_segments("[01:02:03] hello\nworld")
    assert segs[0]["start"] == 3723 and segs[1]["text"] == "world"
    wins = windows([{"start": i, "text": "x" * 300} for i in range(5)])
    assert [w["start"] for w in wins] == [0, 3]


# ── CodeLens ─────────────────────────────────────────────────────────────
def test_codelens_chunking_and_imports():
    py = "import os\n\n@dec\ndef a():\n    return 1\n\nclass B:\n    def m(self):\n        pass\n"
    chunks = chunk_python("x.py", py)
    a = next(c for c in chunks if c["symbol"] == "a")
    assert (a["start"], a["end"]) == (3, 5)  # decorator included, exact lines
    assert any(c["symbol"] == "m" for c in chunks) and any(c["symbol"] == "(module)" for c in chunks)
    ts = chunk_generic("a.ts", "import x from 'y'\nexport function go() {\n  return 1\n}\nexport class K {}\n")
    assert [c["symbol"] for c in ts] == ["(header)", "go", "K"]
    files, readme = read_zip(make_zip())
    assert "node_modules/x/index.js" not in files and "logo.png" not in files and readme.startswith("# Demo")
    assert imports_of("app/main.py", files["app/main.py"], set(files)) == {"app/utils.py"}
    assert imports_of("web/index.ts", files["web/index.ts"], set(files)) == {"web/api.ts"}


def test_codelens_budget_keeps_every_file_and_gives_source_the_spare_chunks():
    from app.products.codelens import budget, coverage

    def chunks_of(path, n):
        return [{"path": path, "start": i, "end": i, "symbol": None, "text": f"{path} {i}"} for i in range(n)]

    chunks = chunks_of("docs/guide.md", 6) + chunks_of("src/core.py", 6) + chunks_of("tests/test_core.py", 6)
    chunks += chunks_of("src/deep/inner/util.py", 6)
    kept = budget(chunks, limit=10)
    per_file = {p: sum(c["path"] == p for c in kept) for p in {c["path"] for c in chunks}}
    assert len(kept) == 10 and all(n >= 1 for n in per_file.values())  # every file still searchable
    assert per_file["src/core.py"] + per_file["src/deep/inner/util.py"] == 8  # the spare chunks went to source
    assert per_file["docs/guide.md"] == per_file["tests/test_core.py"] == 1
    assert kept == [c for c in chunks if c in kept]  # original order kept
    assert budget(chunks, limit=100) == chunks  # under the cap: untouched

    files = {p: "" for p in per_file}
    cover = coverage(files, kept, source_files=2)
    assert cover == {"source_files": 2, "indexed": 4, "searchable": 4, "searchable_source": 2, "partial": False}
    cover = coverage({**files, "src/extra.py": ""}, kept, source_files=3)
    assert cover["partial"] is True and cover["searchable"] < cover["indexed"]


def test_codelens_chunk_cap_is_configurable(monkeypatch):
    from app.products.codelens import MAX_CHUNKS, budget, max_chunks

    chunks = [{"path": f"src/f{i}.py", "start": 1, "end": 1, "symbol": None, "text": "x"} for i in range(300)]
    monkeypatch.setenv("CODELENS_MAX_CHUNKS", "150")
    assert max_chunks() == 150 and len(budget(chunks)) == 150
    for bad in ("", "lots", "5"):  # unset, not a number, or too small to be useful: the default
        monkeypatch.setenv("CODELENS_MAX_CHUNKS", bad)
        assert max_chunks() == MAX_CHUNKS == 300


def test_codelens_stops_indexing_at_the_monthly_limit(app_client, monkeypatch):
    import datetime as dt

    from app.products.codelens import MONTHLY_INDEXES, monthly_indexes

    c = app_client
    svc = c.app.state.suite.code
    month = dt.datetime.now(dt.UTC).strftime("%Y-%m")
    monkeypatch.setenv("CODELENS_MONTHLY_INDEXES", "2")
    bad = parse_sse(c.post("/api/code/repos", json={"url": "https://evil.example/x/y"}).text)
    assert bad[-1][0] == "error" and svc.db.get("usage", month) is None  # a rejected URL uses nothing up
    for name in ("one", "two"):
        events = parse_sse(c.post("/api/code/repos", json={"url": f"https://github.com/acme/{name}"}).text)
        assert events[-1][0] == "done"
    assert svc.db.get("usage", month)["indexes"] == 2
    events = parse_sse(c.post("/api/code/repos", json={"url": "https://github.com/acme/three"}).text)
    assert events[-1][0] == "error" and "this month's limit of 2" in events[-1][1]["message"]
    assert not [e for e, _ in events if e == "stage"]  # refused before downloading anything
    assert svc.db.get("usage", month)["indexes"] == 2
    monkeypatch.setenv("CODELENS_MONTHLY_INDEXES", "3")
    assert parse_sse(c.post("/api/code/repos", json={"url": "https://github.com/acme/three"}).text)[-1][0] == "done"
    for bad_value, expected in (("", MONTHLY_INDEXES), ("many", MONTHLY_INDEXES), ("-1", MONTHLY_INDEXES), ("0", 0)):
        monkeypatch.setenv("CODELENS_MONTHLY_INDEXES", bad_value)
        assert monthly_indexes() == expected
    assert MONTHLY_INDEXES == 60
    # a new month starts from zero
    svc.db.put("usage", {"indexes": 99}, id=month)
    next_month = dt.datetime.now(dt.UTC).replace(day=1) + dt.timedelta(days=32)
    monkeypatch.setenv("CODELENS_MONTHLY_INDEXES", "1")
    svc.month_left(next_month, count=True)
    assert svc.db.get("usage", next_month.strftime("%Y-%m"))["indexes"] == 1


def test_codelens_deletes_indexes_not_opened_for_30_days(app_client):
    import datetime as dt

    c = app_client
    svc = c.app.state.suite.code
    old = parse_sse(c.post("/api/code/repos", json={"url": "https://github.com/acme/old"}).text)[-1][1]["repo"]
    kept = parse_sse(c.post("/api/code/repos", json={"url": "https://github.com/acme/kept"}).text)[-1][1]["repo"]
    assert c.get(f"/api/code/repos/{kept['id']}").status_code == 200  # opening it records last_opened
    assert svc.db.get("repos", kept["id"])["last_opened"]
    now = dt.datetime.now(dt.UTC)
    assert svc.cleanup(now + dt.timedelta(days=20)) == 0  # nothing is 30 days old yet
    svc.db.patch("repos", kept["id"], {"last_opened": (now - dt.timedelta(days=31)).isoformat(timespec="seconds")})
    c.get(f"/api/code/repos/{old['id']}")  # opened just now: stays
    svc._swept = None
    new = parse_sse(c.post("/api/code/repos", json={"url": "https://github.com/acme/new"}).text)[-1][1]["repo"]
    assert svc.db.get("repos", kept["id"]) is None and svc.db.get("repos", old["id"]) is not None  # lazy clean-up ran
    assert svc.db.get_blob(f"{kept['id']}.json") is None and svc.db.get_blob(f"{kept['id']}.npy") is None
    assert c.get(f"/api/code/repos/{kept['id']}").status_code == 404
    svc.db.patch("repos", old["id"], {"last_opened": (now + dt.timedelta(days=10)).isoformat(timespec="seconds")})
    # never opened since indexing: counts from when it was indexed
    assert svc.cleanup(now + dt.timedelta(days=31)) == 1
    assert svc.db.get("repos", new["id"]) is None and svc.db.get("repos", old["id"]) is not None


def test_codelens_read_zip_keeps_source_over_docs_when_over_the_cap(monkeypatch):
    import app.products.codelens as cl

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:  # docs and examples first in the archive, source code last
        for i in range(4):
            z.writestr(f"big-1/docs/page{i}.md", "# page")
            z.writestr(f"big-1/examples/ex{i}.py", "print(1)")
        z.writestr("big-1/src/app/main.py", "def main():\n    pass\n")
        z.writestr("big-1/src/app/db.py", "def connect():\n    pass\n")
        z.writestr("big-1/.github/workflows/ci.yml", "on: push\n")
        z.writestr("big-1/README.md", "# Big")
    monkeypatch.setattr(cl, "MAX_FILES", 4)
    stats: dict[str, int] = {}
    files, readme = cl.read_zip(buf.getvalue(), stats)
    assert set(files) == {"README.md", ".github/workflows/ci.yml", "src/app/main.py", "src/app/db.py"}
    assert readme == "# Big" and stats == {"eligible": 12, "source_files": 4}


def test_codelens_go_and_java_import_edges():
    from app.products.codelens import ImportLookup

    go = {
        "go.mod": "module github.com/acme/shop\n\ngo 1.22\n",
        "main.go": 'package main\n\nimport (\n\t"fmt"\n\tdb "github.com/acme/shop/internal/db"\n)\n',
        "internal/db/conn.go": 'package db\n\nimport "github.com/acme/shop/internal/util"\n',
        "internal/db/conn_test.go": "package db\n",
        "internal/util/strings.go": "package util\n",
    }
    lookup = ImportLookup(go)
    assert imports_of("main.go", go["main.go"], set(go), lookup) == {"internal/db/conn.go"}  # not the _test file
    assert imports_of("internal/db/conn.go", go["internal/db/conn.go"], set(go), lookup) == {"internal/util/strings.go"}
    no_mod = {k: v for k, v in go.items() if k != "go.mod"}
    assert imports_of("main.go", go["main.go"], set(no_mod), ImportLookup(no_mod)) == set()  # no module: no edges

    jvm = {
        "src/main/java/com/acme/App.java": "package com.acme;\n\nimport com.acme.owner.OwnerController;\n"
        "import com.acme.model.*;\nimport java.util.List;\nimport static com.acme.util.Strings.trim;\n",
        "src/main/java/com/acme/owner/OwnerController.java": "package com.acme.owner;\n",
        "src/main/java/com/acme/model/Pet.java": "package com.acme.model;\n",
        "src/main/kotlin/com/acme/model/Owner.kt": "package com.acme.model\n\nimport com.acme.owner.OwnerController as C\n",
        "src/main/java/com/acme/util/Strings.java": "package com.acme.util;\n",
    }
    lookup = ImportLookup(jvm)
    app = "src/main/java/com/acme/App.java"
    assert imports_of(app, jvm[app], set(jvm), lookup) == {
        "src/main/java/com/acme/owner/OwnerController.java",
        "src/main/java/com/acme/model/Pet.java",  # a.b.* is every file in that package's folders,
        "src/main/kotlin/com/acme/model/Owner.kt",  # Kotlin ones included
        "src/main/java/com/acme/util/Strings.java",  # import static: the class one name up
    }
    owner = "src/main/kotlin/com/acme/model/Owner.kt"
    assert imports_of(owner, jvm[owner], set(jvm), lookup) == {"src/main/java/com/acme/owner/OwnerController.java"}


def test_codelens_handover_finds_ci_and_tests_in_every_archive_path():
    from app.products.handover import facts

    repo = {"files": ["app/main.py"], "languages": {"python": 10}, "edges": [],
            "all_paths": ["app/main.py", ".github/workflows/ci.yml", "tests/test_main.py", "Dockerfile"]}  # fmt: skip
    f = facts(repo, [])
    assert f["ci"] == [".github/workflows/ci.yml"] and f["tests"] == ["tests/test_main.py"]
    assert facts({**repo, "all_paths": None}, [])["ci"] == []  # older index, no path list: only the indexed files


def test_codelens_index_ask_tour(app_client):
    c = app_client
    bad = parse_sse(c.post("/api/code/repos", json={"url": "https://evil.example/x/y"}).text)
    assert bad[-1][0] == "error"
    events = parse_sse(c.post("/api/code/repos", json={"url": "https://github.com/acme/demo"}).text)
    assert [e for e, _ in events if e == "stage"] and events[-1][0] == "done"
    preview = next(d for e, d in events if e == "preview")  # what it found, shown while it works
    assert preview["files"] == 6 and preview["title"] == "Demo" and "app" in preview["folders"]
    assert preview["languages"][0]["name"] == "python" and "app/main.py" in preview["sample"]
    assert next(d for e, d in events if e == "found")["edges"] >= 1
    repo = events[-1][1]["repo"]
    assert ["app/main.py", "app/utils.py"] in repo["edges"] and repo["languages"]
    ans = c.post(f"/api/code/repos/{repo['id']}/ask", json={"question": "how is slugify implemented?"}).json()
    assert any(s["path"] == "app/utils.py" for s in ans["sources"])
    tour = c.post(f"/api/code/repos/{repo['id']}/tour").json()
    assert [s["path"] for s in tour["steps"]] == ["app/main.py", "app/utils.py", "web/index.ts"]
    pack = c.post(f"/api/code/repos/{repo['id']}/pack").json()
    assert pack["areas"][0]["paths"] == ["app/main.py"]  # invented paths dropped
    assert pack["run"] == []  # commands not in the README are never shown
    assert [d["day"] for d in pack["week_plan"]] == [1, 2] and pack["reading_path"][0]["path"] == "app/main.py"
    assert pack["questions"] == ["Where does slugify live?"]
    assert c.post(f"/api/code/repos/{repo['id']}/pack").json() == pack  # generated once, then kept
    snip = c.get(f"/api/code/repos/{repo['id']}/file", params={"path": "app/utils.py", "start": 1, "end": 5}).json()
    assert "def slugify" in snip["text"]
    assert c.get(f"/api/code/repos/{repo['id']}/file", params={"path": "../../.env"}).status_code == 404


def test_codelens_handover_document_states_only_what_the_code_shows(app_client):
    c = app_client

    async def fetch(owner, repo, ref):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("svc-1/README.md", "# Svc\nA tiny service.")
            z.writestr(
                "svc-1/app/main.py",
                "import os\n\nKEY = os.environ.get('PAYMENT_API_KEY', 'sk-live-123')\n"
                'DB = os.getenv("DATABASE_URL")\n\n\ndef create_app():\n    return KEY\n',
            )
            z.writestr("svc-1/web/client.ts", "export const base = import.meta.env.VITE_API_URL\n")
            z.writestr("svc-1/package.json", '{"dependencies": {"react": "^18"}, "devDependencies": {"vite": "^5"}}')
            z.writestr("svc-1/tests/test_main.py", "def test_ok():\n    assert True\n")
            z.writestr("svc-1/.github/workflows/ci.yml", "on: push\njobs: {}\n")
        return buf.getvalue()

    c.app.state.suite.code.fetcher = fetch
    repo = parse_sse(c.post("/api/code/repos", json={"url": "https://github.com/acme/svc"}).text)[-1][1]["repo"]
    doc = c.post(f"/api/code/repos/{repo['id']}/handover").json()
    md, page = doc["markdown"], doc["html"]
    assert doc["filename"] == "handover-acme-svc.md" and doc["html_filename"] == "handover-acme-svc.html"
    assert md.startswith("# Hand-over: acme/svc") and "A tiny demo app." in md  # the pack's summary
    for name in ("PAYMENT_API_KEY", "DATABASE_URL", "VITE_API_URL"):  # variable names the code reads...
        assert name in md and name in page
    assert "sk-live-123" not in md and "sk-live-123" not in page  # ...never their values
    assert "react" in md and "vite" in md and "`tests/test_main.py`" in md and "`.github/workflows/ci.yml`" in md
    assert "make deploy" not in md  # a command that isn't in the README is never shown
    assert "To fill in by the outgoing owner" in md and "<script" not in page and page.startswith("<!doctype html>")
    assert c.post("/api/code/repos/nope/handover").status_code == 404


def test_codelens_readiness_checks_with_evidence_and_never_shows_a_secret(app_client):
    c = app_client
    aws = "AKIA" + "ABCDEFGHIJKLMNOP"  # a fake key, built so this file never holds one

    async def fetch(owner, repo, ref):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            readme = (
                "# Svc\n\n```sh\npip install -r requirements.txt\npython -m app.main\n```\nSet DATABASE_URL first.\n"
            )
            z.writestr("svc-1/README.md", readme)
            z.writestr(
                "svc-1/app/main.py",
                "import os\nfrom app import db\n\nKEY = os.environ.get('PAYMENT_API_KEY')\nURL = os.getenv('DATABASE_URL')\n"
                f"AWS = '{aws}'\n\n\ndef run():\n    # TODO: retry failed payments\n    return db.connect()\n",
            )
            z.writestr("svc-1/app/db.py", "def connect():\n    return 1\n")
            z.writestr("svc-1/app/jobs.py", "from app.db import connect\n\n\ndef nightly():\n    return connect()\n")
            z.writestr("svc-1/app/api.py", "from app import db\n\n\ndef handler():\n    return db.connect()\n")
            z.writestr("svc-1/requirements.txt", "fastapi==0.110.0\nhttpx\n")
            z.writestr(
                "svc-1/tests/test_api.py", "from app import api\n\n\ndef test_handler():\n    assert api.handler()\n"
            )
            z.writestr("svc-1/.github/workflows/ci.yml", "on: push\njobs: {}\n")
            z.writestr("svc-1/Dockerfile", "FROM python:3.12\n")  # not indexed, but on the file list
            z.writestr("svc-1/.env.example", "DATABASE_URL=\n")
        return buf.getvalue()

    c.app.state.suite.code.fetcher = fetch
    repo = parse_sse(c.post("/api/code/repos", json={"url": "https://github.com/acme/svc"}).text)[-1][1]["repo"]
    assert "all_paths" not in repo and "meta" not in repo  # kept server-side
    r = c.get(f"/api/code/repos/{repo['id']}/readiness")
    assert r.status_code == 200, r.text
    assert aws not in r.text  # where a secret is, never what it is
    got = r.json()
    status = {x["id"]: x["status"] for x in got["checks"]}
    assert status == {"run": "pass", "config": "warn", "tests": "pass", "ci": "pass", "secrets": "fail", "lock": "warn",
                      "deploy": "pass", "owners": "warn", "licence": "warn", "docs": "warn"}  # fmt: skip
    config = next(x for x in got["checks"] if x["id"] == "config")
    assert config["evidence"] == ["PAYMENT_API_KEY"]  # DATABASE_URL is documented (README, .env.example)
    secrets = got["risks"]["secrets"]
    assert secrets == [{"path": "app/main.py", "line": 6, "kind": "AWS access key", "confidence": "high"}]
    assert {"path": "app/db.py", "used_by": 3, "lines": 3} in got["risks"]["untested_critical"]
    assert all(x["path"] != "app/api.py" for x in got["risks"]["untested_critical"])  # a test imports it
    assert got["risks"]["debt"][0] == {
        "path": "app/main.py",
        "line": 10,
        "tag": "TODO",
        "text": "retry failed payments",
    }
    assert 0 < got["score"] < 80 and got["complete"] is True
    assert "PAYMENT_API_KEY=" in got["starter"][".env.example"] and "@owner-to-fill" in got["starter"]["CODEOWNERS"]
    assert {"from": "tests", "to": "app", "imports": 1} in got["modules"]["edges"]
    assert (
        got["sessions"][0]["title"] == "Run it together" and got["sessions"][-1]["title"] == "Risks and the checklist"
    )
    doc = c.post(f"/api/code/repos/{repo['id']}/handover").json()
    md = doc["markdown"]
    assert aws not in md and aws not in doc["html"]
    assert "Hand-over readiness" in md and "AWS access key in `app/main.py:6`" in md and "```mermaid" in md
    numbers = [int(line.split(".", 1)[0][3:]) for line in md.splitlines() if line.startswith("## ")]
    assert numbers == list(range(1, len(numbers) + 1))  # sections numbered in order
    assert c.get("/api/code/repos/nope/readiness").status_code == 404


def test_flow_validation_and_helpers():
    base = {"name": "x", "nodes": [{"id": "t", "type": "trigger"}, {"id": "o", "type": "output", "data": {"value": "{{nope}}"}}],
            "edges": [{"source": "t", "target": "o"}]}  # fmt: skip
    assert any("unknown node" in e for e in validate(FlowIn.model_validate(base)))
    cyc = {**base, "nodes": [*base["nodes"], {"id": "l", "type": "llm", "data": {"prompt": "hi"}}],
           "edges": [{"source": "t", "target": "l"}, {"source": "l", "target": "o"}, {"source": "o", "target": "l"}]}  # fmt: skip
    assert any("cycle" in e for e in validate(FlowIn.model_validate(cyc)))
    no_trigger = {"name": "x", "nodes": [{"id": "o", "type": "output", "data": {"value": "a"}}]}
    assert "exactly one trigger" in " ".join(validate(FlowIn.model_validate(no_trigger)))
    assert render("Hi {{a}} / {{b.k}}", {"a": "A", "b": {"k": 1}}) == "Hi A / 1"
    assert check("contains", "Price list", "price") and check("gt", "5", "3") and not check("regex", "x", "(")
    for url in ("http://example.com", "https://localhost/x", "https://127.0.0.1/", "https://user:pw@example.com/"):
        with pytest.raises(ValueError):
            asyncio.run(safe_http("GET", url, None))


def test_flow_run_branches_and_webhook(app_client):
    c = app_client
    templates = c.get("/api/flows/templates").json()

    async def fake_http(method, url, body):
        return "HTTP 200\nOur price is great."

    c.app.state.suite.flows.http = fake_http
    flow = c.post("/api/flows", json=templates[0]).json()
    events = parse_sse(c.post(f"/api/flows/{flow['id']}/run", json={"payload": "https://example.com"}).text)
    names = [(e, d.get("node")) for e, d in events]
    assert ("node_end", "out_yes") in names and ("node_skip", "out_no") in names
    assert events[-1][0] == "done" and events[-1][1]["output"].startswith("💰")
    assert c.get(f"/api/flows/{flow['id']}/runs").json()[0]["status"] == "ok"

    hook = c.post("/api/flows", json=templates[1]).json()
    r = c.post(f"/api/hooks/{hook['hook_token']}", json={"text": "Electricity bill ₹1,840 due on the 15th"})
    assert r.status_code == 200 and r.json()["output"].startswith("Saved to Keeper")
    # A webhook has no caller, so its Tara step saves into the site owner's Tara (outside a request: the owner's data).
    assert c.app.state.keeper.store.list("bill")[0].title.lower().startswith("electricity")
    assert c.get("/api/keeper/entries?kind=bill").json() == []  # and never into a visitor's
    assert c.post("/api/hooks/not-a-token", json={}).status_code == 404
    bad = {**templates[0], "nodes": templates[0]["nodes"][:1]}
    assert c.post("/api/flows", json=bad).status_code == 422


# ── Safarnama (its own tests live in products/safarnama/api/tests) ──────
def test_safarnama_api_is_mounted(app_client):
    token = app_client.post("/api/trips/owner")
    assert token.status_code == 201 and token.json()["token"]


# ── Portfolio contact form ───────────────────────────────────────────────
def test_contact_form(app_client):
    c = app_client
    ok = {"name": "Asha", "email": "asha@example.com", "message": "Loved CodeLens, let's talk!"}
    assert c.post("/api/contact", json=ok).status_code == 202
    assert c.post("/api/contact", json={**ok, "email": "not-an-email"}).status_code == 422
    assert c.post("/api/contact", json={**ok, "message": "hi"}).status_code == 422
    assert (
        c.post("/api/contact", json={**ok, "website": "http://spam"}).status_code == 202
    )  # honeypot: silently dropped
    assert c.get("/api/contact").status_code == 404  # inbox hidden without an admin key configured
    assert [m["name"] for m in c.app.state.suite.inbox.list("messages")] == ["Asha"]
