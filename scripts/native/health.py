"""Native readiness checks. Do not load model keys or log study content."""
import logging
import math
import sys
import time

import httpx
import psycopg
import redis
from neo4j import GraphDatabase

from service import app_environment


def check(env):
    with psycopg.connect(dbname="medstatforge", user="medstatforge", host=env["PGHOST"],
                         port=env["PGPORT"], connect_timeout=4) as database:
        revision = database.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        projects = database.execute("SELECT count(*) FROM projects").fetchone()[0]
        collections = [r[0] for r in database.execute(
            "SELECT collection_name FROM project_index_versions WHERE status='active' AND chunk_count>0"
        )]
    queue = redis.Redis.from_url(env["REDIS_URL"], socket_timeout=3)
    queue.ping()
    with httpx.Client(trust_env=False, timeout=5) as client:
        for port in (18080, 18090, 18091, 18000, 15173):
            ready = client.get(f"http://127.0.0.1:{port}/health").raise_for_status().json()
            if ready.get("status") != "ok":
                raise RuntimeError(f"health {port}")
        client.get("http://127.0.0.1:15173/").raise_for_status()
    with GraphDatabase.driver(env["NEO4J_URI"], auth=(env["NEO4J_USERNAME"], env["NEO4J_PASSWORD"]),
                              connection_timeout=4, max_transaction_retry_time=2) as graph:
        graph.verify_connectivity()
    from pymilvus import MilvusClient
    logging.getLogger("pymilvus").setLevel(logging.CRITICAL)
    vectors = MilvusClient(uri=env["MILVUS_URI"], timeout=5)
    try:
        for name in [env["MILVUS_COLLECTION"], env["MEMORY_MILVUS_COLLECTION"], *collections]:
            vectors.query(collection_name=name, filter="", limit=1, output_fields=["id"], timeout=8)
    finally:
        vectors.close()
    response = httpx.post(env["EMBEDDING_SERVICE_URL"] + "/embed", json={"texts": ["统计方法"]},
                          timeout=120, trust_env=False).raise_for_status().json()
    vec = response["vectors"][0]
    if len(vec) != int(env["DENSE_EMBEDDING_DIM"]) or not math.isclose(math.hypot(*vec), 1, abs_tol=1e-4):
        raise ValueError("invalid BGE vector")
    print(f"OK  Web API PostgreSQL({revision}, {projects} projects) Redis Neo4j Milvus "
          f"BGE-M3({len(vec)}) OCR Vision")


if __name__ == "__main__":
    deadline = time.monotonic() + int(sys.argv[1])
    settings = app_environment()
    while True:
        try:
            check(settings)
            break
        except Exception as exc:
            if time.monotonic() >= deadline:
                sys.exit(f"Not ready ({type(exc).__name__}). Check data/.native/full/logs/")
            time.sleep(3)
