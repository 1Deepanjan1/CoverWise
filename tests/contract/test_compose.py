"""Static checks of the Docker Compose files (no Docker engine needed): the AI services stay behind the optional
"ai" profile, the core stack never depends on them, production publishes no internal ports and AI data is on
named volumes. `docker compose config` (HARNESS.md §9) checks the same files with the real Compose parser."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
AI_SERVICES = {
    "knowledge-db", "document-service", "rag-service", "knowledge-seed", "ai-storage-init", "agent-service",
    "knowledge-db-init",
}  # fmt: skip
CORE_SERVICES = {
    "postgres", "auth-service", "customer-service", "catalog-service", "quote-service", "policy-service",
    "payment-service", "claims-service", "notification-service", "api-gateway", "frontend", "storage-init",
}  # fmt: skip


class ComposeLoader(yaml.SafeLoader):
    """SafeLoader that understands Compose's !reset / !override merge tags."""


def _tagged(loader, tag_suffix, node):
    if isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node)
    elif isinstance(node, yaml.MappingNode):
        value = loader.construct_mapping(node)
    else:
        value = loader.construct_scalar(node)
    return {"__tag__": tag_suffix, "value": value}


ComposeLoader.add_multi_constructor("!", _tagged)


def load(rel: str) -> dict:
    return yaml.load((ROOT / rel).read_text(encoding="utf-8"), Loader=ComposeLoader)  # noqa: S506 - SafeLoader subclass


BASE = load("docker-compose.yml")
PROD = load("scripts/deploy/docker-compose.prod.yml")


def deps(service: dict) -> set[str]:
    d = service.get("depends_on", {})
    return set(d) if isinstance(d, dict | list) else set()


def test_ai_services_are_profile_gated():
    services = BASE["services"]
    assert AI_SERVICES <= set(services)
    for name in AI_SERVICES:
        assert services[name].get("profiles") == ["ai"], name
    for name in CORE_SERVICES:
        assert "profiles" not in services[name], f"{name} must start without any profile"


def test_core_never_depends_on_ai_services():
    for name in CORE_SERVICES:
        assert not deps(BASE["services"][name]) & AI_SERVICES, name


def test_ai_switches_default_off():
    gateway = BASE["services"]["api-gateway"]["environment"]
    assert gateway["GATEWAY_AI_ROUTES"] == "${COVERWISE_AI:-false}"
    assert BASE["services"]["frontend"]["build"]["args"]["VITE_ENABLE_AI_FEATURES"] == "${COVERWISE_AI:-false}"
    prod_frontend = PROD["services"]["frontend"]["build"]["args"]
    assert prod_frontend["VITE_ENABLE_AI_FEATURES"] == "${COVERWISE_AI:-false}"


def test_ai_data_is_persistent():
    volumes = set(BASE["volumes"])
    assert {"knowledgedb", "knowledgeblobs", "aiusage"} <= volumes
    s = BASE["services"]
    assert any(v.startswith("knowledgedb:/var/lib/postgresql/data") for v in s["knowledge-db"]["volumes"])
    assert "knowledgeblobs:/data/blobs" in s["document-service"]["volumes"]
    assert s["document-service"]["environment"]["BLOB_DIR"] == "/data/blobs"
    for name in ("document-service", "rag-service"):
        assert any(v.startswith("aiusage:") for v in s[name]["volumes"]), name
        assert s[name]["environment"]["AI_USAGE_DB"].startswith("/data/ai-usage/")


def test_ai_databases_use_restricted_roles_and_no_hardcoded_passwords():
    s = BASE["services"]
    doc_url = s["document-service"]["environment"]["DOCUMENT_DATABASE_URL"]
    rag_url = s["rag-service"]["environment"]["RAG_DATABASE_URL"]
    assert doc_url.startswith("postgresql+psycopg://cw_document:${DOCUMENT_DB_PASSWORD")
    assert rag_url.startswith("postgresql+psycopg://cw_rag:${RAG_DB_PASSWORD")
    for value in s["knowledge-db"]["environment"].values():
        assert value == "postgres" or value.startswith("${"), "knowledge-db secrets must come from .env"
    assert "ports" not in s["knowledge-db"], "the knowledge database is never published to the host"


def test_seed_job_is_one_shot_and_read_only():
    seed = BASE["services"]["knowledge-seed"]
    assert seed["restart"] == "no"
    assert all(v.endswith(":ro") for v in seed["volumes"])
    assert {"api-gateway", "document-service", "rag-service"} <= deps(seed)


def test_prod_publishes_no_internal_ports():
    prod = PROD["services"]
    for name in ("document-service", "rag-service"):
        assert prod[name]["ports"] == {"__tag__": "reset", "value": []}, name
    for name in ("api-gateway", "frontend"):
        ports = prod[name]["ports"]
        assert ports["__tag__"] == "override"
        assert all(p.startswith("127.0.0.1:") for p in ports["value"]), name


# ---------------------------------------------------------------- Docker Hub overlay (publish / pull deploys)
HUB = load("scripts/deploy/docker-compose.hub.yml")
CUSTOM_IMAGES = (CORE_SERVICES - {"postgres", "storage-init"}) | {"document-service", "rag-service", "agent-service"}


def test_hub_overlay_names_every_custom_image_in_one_repository():
    hub = HUB["services"]
    assert set(hub) == CUSTOM_IMAGES | {"knowledge-seed"}
    for name in CUSTOM_IMAGES - {"frontend"}:
        # one private repository, service in the tag, immutable commit tag: <repo>:<service>-<commit>
        assert re.fullmatch(
            rf"\$\{{DOCKERHUB_REPO:\?[^}}]*\}}:{name}-\$\{{IMAGE_TAG:\?[^}}]*\}}", hub[name]["image"]
        ), name
        assert hub[name]["pull_policy"] == "missing"


def test_hub_frontend_has_core_and_ai_variants():
    image = HUB["services"]["frontend"]["image"]
    assert ":frontend${FRONTEND_VARIANT:-}-${IMAGE_TAG" in image
    base_args = BASE["services"]["frontend"]["build"]["args"]
    assert set(base_args) == {"VITE_ENABLE_AI_FEATURES"}  # public UI flag only; never a secret
    assert set(PROD["services"]["frontend"]["build"]["args"]) == {"VITE_API_URL", "VITE_ENABLE_AI_FEATURES"}


def test_hub_seed_job_reuses_document_image_without_building():
    seed = HUB["services"]["knowledge-seed"]
    assert seed["build"] == {"__tag__": "reset", "value": "null"}  # !reset null: no build section
    assert seed["image"] == HUB["services"]["document-service"]["image"]


def test_no_build_args_or_labels_carry_secrets():
    for source in (BASE, PROD, HUB):
        for name, svc in source["services"].items():
            build = svc.get("build") if isinstance(svc.get("build"), dict) else {}
            for key in list(build.get("args") or {}) + list(build.get("labels") or {}):
                assert not any(w in key.upper() for w in ("PASSWORD", "SECRET", "TOKEN", "KEY")), (name, key)


def test_official_images_are_not_republished():
    assert "postgres" not in HUB["services"] and "knowledge-db" not in HUB["services"]
    assert "storage-init" not in HUB["services"] and "ai-storage-init" not in HUB["services"]


# ---------------------------------------------------------------- fixes from the first Azure deployment (2026-12-07)
@pytest.mark.parametrize(
    ("name", "database", "last_step"),
    [("postgres", "coverwise_notification", "SELECT 1"), ("knowledge-db", "coverwise_knowledge", "extname = 'vector'")],
)
def test_database_healthcheck_waits_for_initialisation(name, database, last_step):
    # pg_isready on the local socket also answers while the entrypoint's temporary init server runs (no TCP, roles
    # and databases not created yet), so services started too early. Ready = TCP + the init script's last result.
    health = BASE["services"][name]["healthcheck"]
    test = health["test"][1]
    assert "pg_isready -q -h 127.0.0.1" in test
    assert f"-d {database}" in test and last_step in test and "grep -qx 1" in test
    assert 'PGPASSWORD="$$POSTGRES_PASSWORD"' in test  # $$: read inside the container, never interpolated
    assert health["start_period"] and health["retries"] >= 30


def test_services_also_wait_for_their_database_at_startup():
    factory = (ROOT / "services/common/coverwise_common/app_factory.py").read_text(encoding="utf-8")
    assert "database.wait_until_ready(" in factory


STORAGE = {  # service -> (volume, mount point, storage-init service)
    "customer-service": [("kycdocs", "/data/kyc-documents", "storage-init")],
    "claims-service": [("claimdocs", "/data/claim-documents", "storage-init")],
    "document-service": [
        ("knowledgeblobs", "/data/blobs", "ai-storage-init"),
        ("aiusage", "/data/ai-usage", "ai-storage-init"),
    ],
    "rag-service": [("aiusage", "/data/ai-usage", "ai-storage-init")],
}  # fmt: skip


@pytest.mark.parametrize("service", sorted(STORAGE))
def test_document_volumes_are_repaired_before_the_service_starts(service):
    svc = BASE["services"][service]
    for volume, mount, init in STORAGE[service]:
        assert f"{volume}:{mount}" in svc["volumes"]
        assert svc["depends_on"][init] == {"condition": "service_completed_successfully"}, (service, init)
        init_svc = BASE["services"][init]
        assert any(v.startswith(f"{volume}:/volumes/") for v in init_svc["volumes"]), (init, volume)
    db = "postgres" if init == "storage-init" else "knowledge-db"
    assert svc["depends_on"][db] == {"condition": "service_healthy"}


@pytest.mark.parametrize("name", ["storage-init", "ai-storage-init"])
def test_storage_init_is_minimal_one_shot_root_job(name):
    svc = BASE["services"][name]
    assert svc["image"] == "postgres:16-alpine"  # official image, already pulled: nothing to build or publish
    assert svc["restart"] == "no" and svc["network_mode"] == "none" and svc["read_only"] is True
    assert svc["cap_drop"] == ["ALL"] and set(svc["cap_add"]) == {"CHOWN", "FOWNER", "DAC_READ_SEARCH"}
    assert "no-new-privileges:true" in svc["security_opt"]
    assert "ports" not in svc and "env_file" not in svc and "environment" not in svc  # sees no secrets
    script = svc["command"][0]
    assert "chown -h 10001:10001" in script and 'chmod 0700 "$$d"' in script and "set -eu" in script
    assert svc["volumes"] and all(v.split(":")[1].startswith("/volumes/") for v in svc["volumes"])


@pytest.mark.parametrize("service", sorted(STORAGE) + ["auth-service", "api-gateway", "agent-service"])
def test_images_use_fixed_uid_and_gid_and_own_their_data_directories(service):
    path = ROOT / ("api-gateway" if service == "api-gateway" else f"services/{service}") / "Dockerfile"
    text = path.read_text(encoding="utf-8")
    assert "groupadd --system --gid 10001 appuser && useradd --system --uid 10001 --gid 10001 appuser" in text
    for _volume, mount, _init in STORAGE.get(service, []):
        assert re.search(rf"install -d -o 10001 -g 10001 -m 0700 [^\n]*{re.escape(mount)}", text), (service, mount)


def test_restore_sets_the_same_owner_and_mode():
    restore = (ROOT / "scripts/deploy/restore.sh").read_text(encoding="utf-8")
    assert "chown -R 10001:10001 /data && chmod 0700 /data" in restore


# ---------------------------------------------------------------- agent-service (LangGraph, P0 foundations)
def test_agent_service_is_ai_only_with_its_own_restricted_database():
    svc = BASE["services"]["agent-service"]
    assert svc["profiles"] == ["ai"] and svc["mem_limit"]
    url = svc["environment"]["AGENT_DATABASE_URL"]
    assert url.startswith("postgresql+psycopg://cw_agent:${AGENT_DB_PASSWORD") and url.endswith(
        "@knowledge-db:5432/coverwise_agent"
    )
    assert svc["depends_on"]["knowledge-db"] == {"condition": "service_healthy"}
    assert svc["depends_on"]["knowledge-db-init"] == {"condition": "service_completed_successfully"}
    # No data files: runs, review tasks and checkpoints live in its database. Its only volume (P6) is the shared AI
    # usage ledger, so agent model calls count against the same daily token cap as document- and rag-service.
    assert svc["volumes"] == ["aiusage:/data/ai-usage"]
    assert svc["environment"]["AI_USAGE_DB"] == BASE["services"]["rag-service"]["environment"]["AI_USAGE_DB"]
    assert svc["depends_on"]["ai-storage-init"] == {"condition": "service_completed_successfully"}
    assert BASE["x-service"]["environment"]["AGENT_SERVICE_URL"] == "http://agent-service:8011"
    assert PROD["services"]["agent-service"]["ports"] == {"__tag__": "reset", "value": []}


def test_knowledge_db_init_job_adds_new_databases_to_existing_volumes_safely():
    job = BASE["services"]["knowledge-db-init"]
    assert job["image"] == BASE["services"]["knowledge-db"]["image"]  # already pulled, nothing to publish
    assert job["restart"] == "no" and job["read_only"] is True and job["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in job["security_opt"] and "ports" not in job and "env_file" not in job
    assert job["depends_on"]["knowledge-db"] == {"condition": "service_healthy"}
    assert job["environment"]["REQUIRE_ALL_DB_PASSWORDS"] == "1" and job["environment"]["PGHOST"] == "knowledge-db"
    for key, value in job["environment"].items():
        assert value.startswith("${") or key in ("PGHOST", "POSTGRES_USER", "REQUIRE_ALL_DB_PASSWORDS"), key
    script_mount = "./scripts/db/init-knowledge-db.sh"
    assert any(v.startswith(script_mount) and v.endswith(":ro") for v in job["volumes"])
    assert any(v.startswith(script_mount) for v in BASE["services"]["knowledge-db"]["volumes"])  # same script


def test_knowledge_db_init_script_is_idempotent_and_keeps_existing_roles():
    script = (ROOT / "scripts/db/init-knowledge-db.sh").read_text(encoding="utf-8")
    assert "[agent]=coverwise_agent" in script
    assert r"WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'role') \gexec" in script
    assert r"WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db') \gexec" in script
    assert "ALTER ROLE" not in script  # existing roles and passwords are never changed
    assert script.rstrip().splitlines()[-2].endswith('-c "CREATE EXTENSION IF NOT EXISTS vector;"')  # still last


def test_deploy_kit_knows_the_agent_service():
    lib = (ROOT / "scripts/deploy/lib.sh").read_text(encoding="utf-8")
    assert "AI_SERVICES=(document-service rag-service agent-service)" in lib
    assert "agent:agent" in lib and "KNOWLEDGE_DATABASES_OPTIONAL=(agent)" in lib
    assert "ensure_ai_passwords" in lib and "AGENT_DB_PASSWORD" in lib and "/api/agents/runs" in lib
    assert 'echo "AGENT_DB_PASSWORD=$(rand 40)"' in (ROOT / "scripts/deploy/generate-env.sh").read_text(
        encoding="utf-8"
    )
    assert "ensure_ai_passwords" in (ROOT / "scripts/deploy/ai-profile.sh").read_text(encoding="utf-8")
    restore = (ROOT / "scripts/deploy/restore.sh").read_text(encoding="utf-8")
    assert "KNOWLEDGE_DATABASES_OPTIONAL" in restore and "not in this backup" in restore


def test_agent_image_keeps_tracing_off_and_checkpoints_strict():
    text = (ROOT / "services/agent-service/Dockerfile").read_text(encoding="utf-8")
    for setting in ("LANGSMITH_TRACING=false", "LANGCHAIN_TRACING_V2=false", "LANGGRAPH_STRICT_MSGPACK=true"):
        assert setting in text
    reqs = (ROOT / "services/agent-service/requirements.txt").read_text(encoding="utf-8")
    for pin in ("langgraph==", "langgraph-checkpoint-sqlite==", "langgraph-checkpoint-postgres==", "psycopg-pool=="):
        assert pin in reqs
    assert "langchain-openai" not in reqs and "langsmith" not in reqs  # no model wrappers, no tracing client pinned
