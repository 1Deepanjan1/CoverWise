"""Upload the fictional knowledge PDFs through the API gateway as the admin user, then wait for indexing.

Usage (stack running):  .venv\\Scripts\\python.exe scripts\\knowledge\\seed_knowledge.py
Skips documents whose title already exists. Uses ADMIN_EMAIL / ADMIN_PASSWORD from .env.
"""

import json
import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE = ROOT / "data-seed" / "knowledge"
load_dotenv(ROOT / ".env")
API = os.getenv("GATEWAY_URL", "http://127.0.0.1:8000") + "/api"


def main() -> int:
    with httpx.Client(timeout=60) as http:
        r = http.post(
            f"{API}/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "password": os.environ["ADMIN_PASSWORD"]}
        )
        r.raise_for_status()
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        plan_ids = {p["slug"]: p["id"] for p in http.get(f"{API}/catalog/admin/plans", headers=h).json()}
        current = http.get(f"{API}/documents", headers=h).json()
        existing = {d["title"] for d in current}
        manifest = json.loads((KNOWLEDGE / "manifest.json").read_text(encoding="utf-8"))
        uploaded = []
        if "--reindex" in sys.argv:  # re-run extraction/chunking/embedding for every active document
            for d in current:
                if d["is_active"] and d["versions"]:
                    http.post(f"{API}/documents/{d['id']}/reindex", headers=h).raise_for_status()
                    uploaded.append(d["id"])
            print(f"reindex requested for {len(uploaded)} documents")
        for item in manifest:
            if item["title"] in existing:
                print(f"skip   {item['title']} (already uploaded)")
                continue
            form = {"title": item["title"], "doc_type": item["doc_type"], "visibility": item["visibility"]}
            if item["category"]:
                form["category"] = item["category"]
            if item["provider"]:
                form["provider"] = item["provider"]
            if item["plan_slug"] and item["plan_slug"] in plan_ids:
                form["plan_id"] = str(plan_ids[item["plan_slug"]])
            files = {"file": (item["file"], (KNOWLEDGE / item["file"]).read_bytes(), "application/pdf")}
            r = http.post(f"{API}/documents", data=form, files=files, headers=h)
            if r.status_code != 202:
                print(f"FAIL   {item['title']}: {r.status_code} {r.text[:200]}")
                return 1
            uploaded.append(r.json()["id"])
            print(f"upload {item['title']} -> document {r.json()['id']}")

        deadline = time.time() + 180
        while uploaded and time.time() < deadline:
            docs = {d["id"]: d for d in http.get(f"{API}/documents", headers=h).json()}
            states = {i: docs[i]["versions"][-1]["status"] for i in uploaded}
            if all(s in ("INDEXED", "FAILED") for s in states.values()):
                break
            time.sleep(1)
        docs = http.get(f"{API}/documents", headers=h).json()
        failed = [d["title"] for d in docs if d["versions"] and d["versions"][-1]["status"] != "INDEXED"]
        chunks = sum(d["versions"][-1]["chunk_count"] for d in docs if d["versions"])
        print(f"\n{len(docs)} documents, {chunks} chunks indexed, {len(failed)} not indexed")
        for title in failed:
            print(f"  not indexed: {title}")
        return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
