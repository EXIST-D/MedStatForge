#!/usr/bin/python3
"""Control this checkout's native services. Keep the SQLite preview independent."""
import os
import subprocess
import sys
import tempfile
import time

from service import BASE, CONF, PYTHON, ROOT, RUN, SCRIPTS, SUPERVISOR, app_environment, backend, environment

os.umask(0o077)
env = environment()
env["PYTHONPATH"] = str(SUPERVISOR)
config = CONF / "stack.ini"
control = [sys.executable, "-m", "supervisor.supervisorctl", "-c", str(config)]
daemon = [sys.executable, "-m", "supervisor.supervisord", "-c", str(config)]


def write_config(name, programs):
    socket = RUN / (name + ".sock")
    content = f"""[unix_http_server]
file={socket}
chmod=0600

[supervisord]
pidfile={RUN}/{name}.pid
logfile={BASE}/logs/{name}.log
logfile_maxbytes=5MB
logfile_backups=2
childlogdir={BASE}/logs
umask=077
minfds=1024

[rpcinterface:supervisor]
supervisor.rpcinterface_factory=supervisor.rpcinterface:make_main_rpcinterface

[supervisorctl]
serverurl=unix://{socket}

"""
    for priority, program in enumerate(programs, start=10):
        extra = "stopsignal=INT" if program == "postgres" else ""
        group_stop = program not in {"neo4j", "vector", "api", "ocr", "vision"}
        content += f"""[program:{program}]
command="{PYTHON}" "{SCRIPTS}/service.py" {program}
directory={BASE}
priority={priority}
autostart=true
autorestart=true
startsecs=3
startretries=6
stopwaitsecs={180 if program == 'vector' else 90}
stopasgroup={str(group_stop).lower()}
killasgroup=true
redirect_stderr=true
stdout_logfile={BASE}/logs/{'vector-console' if program == 'vector' else program}.log
stdout_logfile_maxbytes=10MB
stdout_logfile_backups=2
{extra}

"""
    (CONF / (name + ".ini")).write_text(content)


def call(*args, silent=False):
    return subprocess.run([*control, *args], env=env, cwd=BASE, stdout=subprocess.DEVNULL if silent else None,
                          stderr=subprocess.DEVNULL if silent else None).returncode


def health(wait=0):
    if wait:
        print("Waiting for local services and model warm-up…", flush=True)
    elif call("pid", silent=True):
        sys.exit("Stack is stopped. Run python3 scripts/native/manage.py start")
    result = subprocess.run([PYTHON, SCRIPTS / "health.py", str(wait)], env=environment())
    status = call("status")
    nested = subprocess.run([*control[:-1], str(CONF / "vector.ini"), "status"], env=env)
    return result.returncode or status or nested.returncode


def main():
    args = sys.argv[1:] or ["status"]
    if not PYTHON.is_file() or not SUPERVISOR.is_dir() or not (CONF / "activated").exists():
        sys.exit("Native runtime not provisioned. See scripts/native/README.md")
    if args[0] == "test-api":
        with tempfile.TemporaryDirectory(prefix="msf-api-") as tmp:
            isolated = environment()
            isolated.update(
                DATABASE_URL=f"sqlite:///{tmp}/test.sqlite", STORAGE_ROOT=f"{tmp}/storage",
                MEDICAL_SKILL_ROOT=str(ROOT / "integrations/medical-analysis-skill"),
                REDIS_URL=f"unix://{tmp}/unused.sock", EMBEDDING_ENABLED="false",
                MILVUS_ENABLED="false", MEMORY_GRAPH_ENABLED="false",
                PATH=str(PYTHON.parent) + ":" + isolated["PATH"],
            )
            return subprocess.run([PYTHON, "-m", "pytest", "-q", *(args[1:] or ["tests"])],
                                  env=isolated, cwd=ROOT / "services/api").returncode
    if args == ["check-r"]:
        backend(["Rscript", "--vanilla", SCRIPTS / "check_r.R"], app_environment(), ROOT)
    if args == ["health"]:
        return health()
    if args == ["start"]:
        if call("pid", silent=True) == 0:
            if call("status", silent=True):
                call("start", "all")
            nested = [*control[:-1], str(CONF / "vector.ini")]
            if subprocess.run([*nested, "status"], env=env, stdout=subprocess.DEVNULL).returncode:
                subprocess.run([*nested, "start", "all"], env=env)
        else:
            write_config("vector", ["etcd", "minio", "milvus", "vector_socket"])
            write_config("stack", ["postgres", "redis", "neo4j", "vector", "milvus_port",
                                   "embedding", "ocr", "vision", "api", "web", "worker"])
            subprocess.run(daemon, env=env, cwd=BASE, check=True)
            for _ in range(30):
                if call("pid", silent=True) == 0:
                    break
                time.sleep(0.2)
            else:
                return 1
        time.sleep(4)
        return health(wait=180)
    if args == ["stop"]:
        if call("pid", silent=True) != 0:
            return 0
        result = call("shutdown")
        for _ in range(180):
            if not (RUN / "stack.pid").exists():
                return result
            time.sleep(1)
        return 1
    if args[0] == "vector":
        control[-1] = str(CONF / "vector.ini")
        return call(*(args[1:] or ["status"]))
    return call(*args)


if __name__ == "__main__":
    sys.exit(main())
