"""Run one MedStatForge Linux service from this checkout's restored files."""
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parents[1]
BASE = ROOT / "data/.native/full"
RT = BASE / "runtime"
STATE = BASE / "state"
RUN = BASE / "run"
CONF = BASE / "conf"
PYTHON = BASE.parent / ".venv/bin/python"
SOCAT = RT / "socat/usr/bin/socat"
ML = RT / "ml"
GRAPH = RT / "graph/var/lib/neo4j"
BIND = ["bwrap", "--die-with-parent", "--bind", "/", "/", "--dev-bind", "/dev", "/dev", "--proc", "/proc"]
DATA = ["--tmpfs", "/var/lib", "--bind", STATE / "project_data", "/var/lib/medstatforge"]
# XeLaTeX reads the system's prebuilt formats. Do not generate user formats in a worker.
if Path("/var/lib/texmf").is_dir():
    DATA += ["--ro-bind", "/var/lib/texmf", "/var/lib/texmf"]
LIB = ML / "usr/local/lib/python3.12/site-packages"
SUPERVISOR = RT / "supervisor"


def environment():
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8", "TZ": "Asia/Shanghai",
        "HOME": os.environ["HOME"], "PYTHONNOUSERSITE": "1",
        "PYTHON_DOTENV_DISABLED": "1",
        "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "OPENBLAS_NUM_THREADS": "2", "OMP_NUM_THREADS": "4", "MKL_NUM_THREADS": "4",
        "GOMAXPROCS": "4", "RAYON_NUM_THREADS": "4", "TOKENIZERS_PARALLELISM": "false",
        "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
    }


def app_environment():
    env = environment()
    env.update({
        "PGHOST": str(RUN), "PGPORT": "15432",
        "DATABASE_URL": "postgresql+psycopg://medstatforge@/medstatforge",
        "REDIS_URL": f"unix://{RUN}/redis.sock?db=0",
        "STORAGE_ROOT": "/var/lib/medstatforge",
        "MEDICAL_SKILL_ROOT": str(ROOT / "integrations/medical-analysis-skill"),
        "MILVUS_ENABLED": "true", "MILVUS_URI": "http://127.0.0.1:19530",
        "MILVUS_COLLECTION": "medstatforge_chunks_native_v1", "MEMORY_MILVUS_COLLECTION": "medstatforge_memory_native_v1",
        "EMBEDDING_ENABLED": "true", "EMBEDDING_MODEL": "BAAI/bge-m3",
        "EMBEDDING_SERVICE_URL": "http://127.0.0.1:18080", "EMBEDDING_TIMEOUT_SECONDS": "120",
        "DENSE_EMBEDDING_DIM": "1024", "EMBEDDING_SERVICE_REQUIRED": "true",
        "OCR_SERVICE_URL": "http://127.0.0.1:18090", "VISION_SERVICE_URL": "http://127.0.0.1:18091",
        "MEMORY_GRAPH_ENABLED": "true", "NEO4J_URI": "bolt://127.0.0.1:17687",
        "NEO4J_USERNAME": "neo4j", "NEO4J_PASSWORD": (CONF / "neo4j.key").read_text().strip(),
        "CORS_ORIGINS": "http://127.0.0.1:15173,http://localhost:15173",
        "TRASH_AUTO_PURGE_DAYS": "0", "FONTCONFIG_FILE": str(CONF / "fonts.conf"),
        "PATH": "/opt/R/4.4.2/bin:" + str(PYTHON.parent) + ":" + env["PATH"],
    })
    if (STATE / "reranker/model.safetensors").is_file():
        env.update(RERANK_MODEL="BAAI/bge-reranker-v2-m3",
                   RERANK_BINDING_HOST=env["EMBEDDING_SERVICE_URL"], RERANK_TIMEOUT_SECONDS="120")
    return env


def execute(command, env, cwd=BASE):
    os.chdir(cwd)
    command = [str(v) for v in command]
    if command[0] == "bwrap":
        # Let the service (especially the inner Supervisor/Neo4j) exit before
        # the namespace goes away. Terminating bwrap first kills its child.
        reader, writer = os.pipe()
        with os.fdopen(reader) as info, os.fdopen(writer, "w") as output:
            process = subprocess.Popen(
                ["bwrap", "--info-fd", str(writer), *command[1:]], env=env, pass_fds=(writer,),
            )
            output.close()
            child = json.load(info)["child-pid"]

        def terminate(signum, _frame):
            try:
                os.kill(child, signum)
            except ProcessLookupError:
                pass

        signal.signal(signal.SIGTERM, terminate)
        sys.exit(process.wait())
    os.execvpe(command[0], command, env)


def backend(command, env, cwd):
    execute([*BIND, *DATA, "--tmpfs", "/opt", "--ro-bind", RT / "stats/opt/R", "/opt/R",
             "--ro-bind", ROOT / "integrations/medical-analysis-skill", "/opt/medical-skill",
             "--", *command], env, cwd)


def run(name):
    env = environment()
    if name == "postgres":
        env["LD_LIBRARY_PATH"] = str(RT / "pg/compat")
        execute([RT / "pg/usr/lib/postgresql/16/bin/postgres", "-D", STATE / "postgres_data",
                 "-c", "listen_addresses=", "-p", "15432", "-k", RUN,
                 "-c", f"hba_file={CONF}/pg_hba.conf", "-c", "unix_socket_permissions=0700"], env)
    if name == "redis":
        base = RT / "redis"
        execute([base / "lib/ld-musl-x86_64.so.1", "--library-path", f"{base}/usr/lib:{base}/lib",
                 base / "usr/local/bin/redis-server", CONF / "redis.conf"], env)
    if name == "neo4j":
        env["NEO4J_HOME"] = "/opt/neo4j"
        execute([*BIND, "--tmpfs", "/opt", "--bind", GRAPH, "/opt/neo4j",
                 "--", "/opt/neo4j/bin/neo4j", "console"], env)
    if name == "vector":
        env["PYTHONPATH"] = str(SUPERVISOR)
        execute([*BIND, "--unshare-net", "--tmpfs", "/var/lib", "--bind", STATE / "milvus_data",
                 "/var/lib/milvus", "--tmpfs", "/tmp", "--tmpfs", "/run",
                 "--", "/usr/bin/python3", "-m", "supervisor.supervisord", "-n", "-c", CONF / "vector.ini"], env)
    if name == "etcd":
        execute([RT / "etcd/usr/local/bin/etcd", "--data-dir", STATE / "etcd_data",
                 "--listen-client-urls=http://127.0.0.1:2379", "--advertise-client-urls=http://127.0.0.1:2379",
                 "--listen-peer-urls=http://127.0.0.1:2380", "--log-level=warn"], env)
    if name in ("minio", "milvus"):
        password = (CONF / "minio.key").read_text().strip()
        if name == "minio":
            env.update(MINIO_ROOT_USER="medstatforge", MINIO_ROOT_PASSWORD=password, MINIO_BROWSER="off")
            execute([RT / "minio/usr/bin/minio", "server", "--address", "127.0.0.1:9000", STATE / "minio_data"], env)
        vector = RT / "vector"
        env.update(LD_LIBRARY_PATH=f"{vector}/milvus/lib:{vector}/compat",
                   ETCD_ENDPOINTS="127.0.0.1:2379", MINIO_ADDRESS="127.0.0.1:9000",
                   MINIO_ACCESS_KEY_ID="medstatforge", MINIO_SECRET_ACCESS_KEY=password,
                   MINIO_ACCESS_KEY="medstatforge", MINIO_SECRET_KEY=password,
                   MILVUSCONF=str(vector / "milvus/configs"), COMMON_STORAGETYPE="remote")
        execute([vector / "milvus/bin/milvus", "run", "standalone"], env, vector / "milvus")
    if name == "vector_socket":
        execute([SOCAT, f"UNIX-LISTEN:{RUN}/milvus.sock,unlink-early,mode=0600,fork", "TCP:127.0.0.1:19530"], env)
    if name == "milvus_port":
        execute([SOCAT, "TCP4-LISTEN:19530,bind=127.0.0.1,reuseaddr,fork", f"UNIX-CONNECT:{RUN}/milvus.sock"], env)
    if name in ("embedding", "ocr", "vision"):
        port = {"embedding": "18080", "ocr": "18090", "vision": "18091"}[name]
        env.update(PYTHONPATH=str(LIB), LD_LIBRARY_PATH=str(ML / "compat"),
                   TESSDATA_PREFIX=str(ML / "usr/share/tesseract-ocr/5/tessdata"),
                   MODELSCOPE_CACHE=str(STATE / ("embedding_model_cache" if name == "embedding" else "vision_model_cache") / "modelscope"),
                   HF_HOME=str(STATE / "vision_model_cache/huggingface"), VISION_ALLOW_MODEL_DOWNLOAD="false",
                   VISION_CAPTION_MODEL=str(STATE / "vision_model_cache/blip"),
                   VISION_CLASSIFIER_MODEL=str(STATE / "vision_model_cache/clip"),
                   STORAGE_ROOT="/var/lib/medstatforge", PATH=f"{ML}/usr/bin:" + env["PATH"])
        if name == "embedding" and (STATE / "reranker/model.safetensors").is_file():
            env.update(LOCAL_RERANK_PATH=str(STATE / "reranker"))
        prefix = [] if name == "embedding" else [*BIND, "--tmpfs", "/var/lib", "--ro-bind",
                                                  STATE / "project_data", "/var/lib/medstatforge", "--"]
        execute([*prefix, PYTHON, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", port, "--no-access-log"], env, ROOT / "services" / name)
    if name in ("api", "worker"):
        env = app_environment()
        if name == "api":
            config = CONF / "models.env"
            if config.is_file():
                from dotenv import dotenv_values
                for key, value in dotenv_values(config, interpolate=False).items():
                    if value and (key.startswith(("OPENAI_", "MODEL_", "RERANK_")) or key in ("FAST_MODEL","GRADE_MODEL","AGENT_MODEL")):
                        env[key] = value
            command = [PYTHON, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "18000", "--no-access-log"]
        else:
            command = [PYTHON, "-m", "app.worker"]
        backend(command, env, ROOT / "services/api")
    if name == "web":
        script = """
import { createServer } from 'vite'
const server = await createServer({
  server: {
    host: '127.0.0.1', port: 15173, strictPort: true,
    proxy: { '/api': 'http://127.0.0.1:18000', '/health': 'http://127.0.0.1:18000' }
  }
})
await server.listen()
server.printUrls()
"""
        execute(["node", "--input-type=module", "-e", script], env, ROOT / "apps/web")
    raise SystemExit("Unknown service: " + name)


if __name__ == "__main__":
    os.umask(0o077)
    run(sys.argv[1])
