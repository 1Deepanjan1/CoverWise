"""Static checks of the Docker Compose files (no Docker engine needed): the AI services stay behind the optional
"ai" profile, the core stack never depends on them, production publishes no internal ports and AI data is on
named volumes. `docker compose config` (HARNESS.md §9) checks the same files with the real Compose parser."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
AI_SERVICES = {"knowledge-db", "document-service", "rag-service", "knowledge-seed"}
CORE_SERVICES = {
    "postgres", "auth-service", "customer-service", "catalog-service", "quote-service", "policy-service",
    "payment-service", "claims-service", "notification-service", "api-gateway", "frontend",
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
CUSTOM_IMAGES = (CORE_SERVICES - {"postgres"}) | {"document-service", "rag-service"}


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
