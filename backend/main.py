import asyncio
import contextlib
import hashlib
import importlib.metadata
import json
import math
import os
import re
import secrets
import signal
import sqlite3
import tempfile
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import httpx
import redis.asyncio as redis
from redis import exceptions as redis_errors
from cryptography.fernet import Fernet
from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from starlette.background import BackgroundTask
from .localization import language, translate, CATALOG
from prometheus_client.parser import text_string_to_metric_families
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Literal

from .inheritance import comparison_parent, effective_job
from .deletion import deletion_targets, active_deletion_runs
from .source_files import metadata, fingerprint, parser_key, inspect_file
from .audit import Audit, SCHEMA as AUDIT_SCHEMA
from . import runtime_adapters as adapters, json_keys
from . import comparison_results, target_keys, import_sources as sources, import_runner as imports, json_import
from .ingest import replicate as managed_replicate, client as binary_client
from .redis_checks import check_mode
from .mongo_source import import_mongo, mongo_client, validate_filter, manifest_signature

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("DATA_DIR", str(ROOT / "data")))
RUNTIME = json.loads((ROOT / "runtime.json").read_text())
ACTIVE = {"QUEUED", "STARTING", "RUNNING", "CANCELLING"}
KINDS = RUNTIME["verified_commands"]
MAX_RUNS = max(1, min(8, int(os.getenv("MAX_CONCURRENT_RUNS", "3"))))
telemetry, clients, subscriber_tasks, run_tasks, processes, metrics = {}, {}, {}, {}, {}, {}
reserved_ports = set()
activity = deque(maxlen=800)
series = defaultdict(lambda: deque(maxlen=60))
log_cache = defaultdict(lambda: deque(maxlen=500))
event_totals = defaultdict(int)
capabilities, latest_release = {}, {"status": "unchecked"}
semaphore = asyncio.Semaphore(MAX_RUNS)
db = None
cipher = None
file_locks = defaultdict(asyncio.Lock)


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return uuid.uuid4().hex[:12]


def setup_store():
    global db, cipher
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    (DATA / "files").mkdir(exist_ok=True)
    keyfile = DATA / "secret.key"
    if not keyfile.exists():
        fd = os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(Fernet.generate_key())
    cipher = Fernet(keyfile.read_bytes())
    db = sqlite3.connect(DATA / "workbench.sqlite3")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
      CREATE TABLE IF NOT EXISTS objects (kind TEXT,id TEXT,body TEXT,PRIMARY KEY(kind,id));
      CREATE TABLE IF NOT EXISTS logs (seq INTEGER PRIMARY KEY AUTOINCREMENT,run TEXT,body TEXT);
      CREATE INDEX IF NOT EXISTS logs_run ON logs(run,seq);
    """)
    db.executescript(AUDIT_SCHEMA)
    db.commit()


def objects(kind, include_deleted=False):
    rows = [json.loads(r[0]) for r in db.execute("SELECT body FROM objects WHERE kind=? ORDER BY rowid", (kind,))]
    return [r for r in rows if include_deleted or kind != "job" or not r.get("deleted_at")]



def get(kind, ident, include_deleted=False):
    row = db.execute("SELECT body FROM objects WHERE kind=? AND id=?", (kind, ident)).fetchone()
    if not row:
        raise HTTPException(404, "항목을 찾을 수 없습니다")
    obj = json.loads(row[0])
    if kind == "job" and obj.get("deleted_at") and not include_deleted:
        raise HTTPException(404, "삭제된 작업입니다. 삭제한 항목에서 복원하세요")
    return obj


def put(kind, obj):
    db.execute("INSERT INTO objects VALUES (?,?,?) ON CONFLICT(kind,id) DO UPDATE SET body=excluded.body", (kind, obj["id"], json.dumps(obj, ensure_ascii=False)))
    db.commit()
    return obj


def secret_profile(ident):
    row = get("profile", ident)
    return json.loads(cipher.decrypt(row["encrypted"].encode())) | {"id": ident}


def public_profile(ident):
    p = secret_profile(ident)
    p.setdefault('product','redis')
    if p['product'] in adapters.REDIS and p.get('connection_mode', 'legacy') == 'legacy':
        p['connection_mode'] = 'cluster' if p.get('cluster') else 'proxy'
    p.setdefault('bloom_enabled',p['product']=='enterprise')
    p.setdefault('deployment','standard')
    return {k: v for k, v in p.items() if k not in {"password"}} | {"has_password": bool(p.get("password"))}


def save_profile(p):
    ident = p.pop("id", None) or uid()
    put("profile", {"id": ident, "encrypted": cipher.encrypt(json.dumps(p).encode()).decode()})
    return public_profile(ident)


def safe_error(exc):
    # Connection exceptions can embed URIs, so return only the class and a stable explanation.
    return f"{type(exc).__name__}: 연결·인증·권한 또는 서버 상태를 확인하세요"


def redact(text):
    text = re.sub(r"((?:rediss?|mongodb(?:\+srv)?)://)[^\s/@]+:[^\s/@]*@", r"\1***@", text)
    for item in objects("profile"):
        p = secret_profile(item["id"])
        if p.get("password"):
            text = text.replace(p["password"], "***")
    return re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)[:4000]


def add_log(run, message, level="INFO", origin="workbench"):
    row = {"time": now(), "level": level, "message": redact(message), "origin": origin}
    db.execute("INSERT INTO logs(run,body) VALUES (?,?)", (run, json.dumps(row, ensure_ascii=False)))
    seq = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    row["seq"] = seq
    log_cache[run].append(row)
    db.execute("DELETE FROM logs WHERE seq IN (SELECT seq FROM logs WHERE run=? ORDER BY seq DESC LIMIT -1 OFFSET 2000)", (run,))
    db.commit()


class Profile(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    url: str
    username: str = ""
    password: str | None = None
    cluster: bool = False
    observe: bool = True
    mask_keys: bool = True
    product: Literal['redis','enterprise','mongodb','databricks','snowflake','postgresql','mysql'] = 'redis'
    connector: dict = Field(default_factory=dict)
    connection_mode: Literal['legacy','proxy','cluster'] = 'legacy'
    bloom_enabled: bool | None = None
    deployment: Literal['standard','active-active'] = 'standard'

    @field_validator('url')
    @classmethod
    def valid_url_syntax(cls,value):
        p=urlparse(value)
        if p.scheme in {'redis','rediss'}:
            if p.path and not re.fullmatch(r'/\d+',p.path):raise ValueError('DB 번호는 정수여야 합니다')
        return value

    @model_validator(mode='after')
    def valid_connection(self):
        p=urlparse(self.url)
        if self.product in sources.JDBC:
            sources.jdbc_url(self.model_dump())
            self.cluster=False
            self.observe=False
            self.bloom_enabled=False
            return self
        if self.product in adapters.CLOUD:
            adapters.validate_profile(self.product,self.url,self.connector)
            self.cluster=False;self.observe=False;self.bloom_enabled=False
            return self
        allowed={'mongodb','mongodb+srv'} if self.product=='mongodb' else {'redis','rediss'}
        if p.scheme not in allowed or not p.hostname or p.username or p.password or p.fragment:
            raise ValueError('Use a supported database URL and enter credentials separately')
        if self.product=='mongodb':
            from urllib.parse import parse_qs
            params=parse_qs(p.query)
            for key,values in params.items():
                if re.search('pass|secret|token',key,re.I) or key.lower() in {'tlsinsecure','tlsallowinvalidcertificates','tlsallowinvalidhostnames'} and any(v.lower()=='true' for v in values):
                    raise ValueError('Unsafe MongoDB URL option')
            self.cluster=False;self.observe=False;self.bloom_enabled=False
        else:
            if p.query:raise ValueError('Redis URL query parameters are not supported')
            try:
                if p.port == 0:
                    raise ValueError
            except ValueError:
                raise ValueError("Redis 포트는 1~65535 사이여야 합니다.") from None
            if p.path and not re.fullmatch(r'/\d+',p.path):raise ValueError('DB 번호는 정수여야 합니다')
            if self.connection_mode == 'legacy':
                self.connection_mode = 'cluster' if self.cluster else 'proxy'
            self.cluster = self.connection_mode == 'cluster'
            if self.cluster and p.path and p.path != '/0':
                raise ValueError('클러스터 연결은 DB 0만 지원합니다. URL에서 DB 번호를 생략하거나 /0을 사용하세요.')
            if self.product=='enterprise' and self.bloom_enabled is None:self.bloom_enabled=True
            if self.deployment=='active-active':self.bloom_enabled=False
        return self


class Job(BaseModel):
    parent_job_id: str = ""
    engine: str = ""
    options_version: str = ""
    connector: dict = Field(default_factory=dict)
    name: str = Field(min_length=1, max_length=100)
    workspace: str = Field(default="데이터 이전", min_length=1, max_length=80)
    kind: str = "replicate"
    source_id: str = ""
    target_id: str = ""
    options: dict = Field(default_factory=dict)
    arguments: list[str] = Field(default_factory=list)
    redis_command: str = ""
    key_template: str = ""
    file_id: str = ""
    source_mode: str = ""
    import_config: sources.Config | None = None
    check_target_keys: bool = False
    watch_file: bool = True
    duplicate_policy: Literal['off','skip','observe'] = 'off'
    ingest: dict = Field(default_factory=dict)


def resolve_job(job):
    return effective_job(job, objects("job"), capabilities.get("compare", {}).get("options", []))


def bind_comparisons():
    """Persist unique legacy relationships before a parent can change endpoints."""
    jobs = objects("job")
    for job in jobs:
        parent = comparison_parent(job, jobs)
        if parent and not job.get("parent_job_id"):
            put("job", job | {"parent_job_id": parent["id"]})


def redis_client(profile, *, health_check_interval=15):
    return redis.Redis.from_url(profile["url"], username=profile.get("username") or None,
        password=profile.get("password") or None, decode_responses=True, socket_timeout=3,
        socket_connect_timeout=3, health_check_interval=health_check_interval)


def redis_password(body, old):
    if body.password is not None:
        return body.password
    if not old or not old.get("password"):
        return ""
    # Never send a stored secret to a different server during validation.
    def endpoint(url):
        parsed = urlparse(url)
        return parsed.scheme, parsed.hostname, parsed.port or 6379

    if old.get("product", "redis") not in adapters.REDIS or endpoint(old["url"]) != endpoint(body.url):
        raise HTTPException(422, "Re-enter the password for a changed endpoint.")
    return old["password"]


async def check_redis_connection(profile):
    """Test the configured endpoint before doing any cluster discovery."""
    try:
        client = redis_client(profile, health_check_interval=0)
        try:
            async with asyncio.timeout(4):
                if await client.ping() is not True:
                    raise HTTPException(422, "Redis PING에 PONG 응답이 없습니다. Redis 주소와 포트를 확인하세요.")
            return await check_mode(client, profile, node_clients)
        finally:
            await client.aclose()
    except redis_errors.AuthenticationError:
        detail = "Redis PING 인증에 실패했습니다. ACL 사용자와 비밀번호를 확인하세요."
    except redis_errors.NoPermissionError:
        detail = "Redis PING 권한이 없습니다. ACL에서 PING 명령을 허용하세요."
    except (TimeoutError, redis_errors.TimeoutError):
        detail = "Redis PING 응답 시간이 초과됐습니다. 주소와 네트워크를 확인하세요."
    except (redis_errors.ConnectionError, OSError):
        if urlparse(profile["url"]).hostname in {"localhost", "127.0.0.1", "::1"}:
            detail = "Redis PING 연결 실패. Docker에서 localhost는 Workbench 컨테이너입니다. 호스트의 Redis에는 host.docker.internal을 사용해 보세요."
        else:
            detail = "Redis PING 연결 실패. Workbench에서 접근할 수 있는 주소인지 확인하고 포트와 TLS 설정을 점검하세요."
    except (redis_errors.RedisError, ValueError, OverflowError):
        detail = "Redis PING 실패. Redis 서버 상태와 DB 번호, 연결 설정을 확인하세요."
    # Driver exceptions may contain addresses or credentials.
    raise HTTPException(422, detail)


async def node_clients(p):
    if not p.get("cluster"):
        return [("standalone", redis_client(p))]
    u = urlparse(p["url"])
    cluster = redis.RedisCluster(host=u.hostname, port=u.port or 6379, username=p.get("username") or None,
        password=p.get("password") or None, ssl=u.scheme == "rediss", decode_responses=True,
        socket_timeout=3, socket_connect_timeout=3, require_full_coverage=True)
    try:
        await cluster.initialize()
        return [(f"{n.host}:{n.port}", redis.Redis(host=n.host, port=n.port,
            username=p.get("username") or None, password=p.get("password") or None,
            ssl=u.scheme == "rediss", decode_responses=True, socket_timeout=3,
            socket_connect_timeout=3)) for n in cluster.get_primaries()]
    finally:
        await cluster.aclose()


def notification_status(flags):
    if flags is None:
        return "unknown"
    if not flags:
        return "disabled"
    expanded = set(flags)
    if "A" in expanded:
        expanded.update("g$lshztdxe")
    # RIOT's source and this observer both subscribe to keyspace (K) channels.
    # RIOTX 1.15.1 validates both K and E (even though this observer uses K channels).
    return "enabled" if set("KEg$lshzxe").issubset(expanded) else "partial"


async def probe(p):
    if p.get('product') in sources.JDBC: return
    if p.get('product') in adapters.CLOUD:
        telemetry[p['id']]={'id':p['id'],'complete':False,'keys':None,'notifications':'not-applicable','subscriber':'off','validation':'not-verified','scope':'External CDC connector; source counts unavailable','sampled_at':now()}
        return telemetry[p['id']]
    ident = p["id"]
    if p.get('product')=='mongodb':
        c=mongo_client(p)
        try:
            await c.admin.command('ping')
            telemetry[ident]={'id':ident,'complete':True,'sampled_at':now(),'updated_at':now(),'subscriber':'off','keys':None,'notifications':'not-applicable','scope':'MongoDB collection count is reported by the import job'}
        except Exception as exc:
            telemetry[ident]={'id':ident,'complete':False,'error':safe_error(exc),'keys':None,'notifications':'not-applicable'}
        finally:await c.close()
        return
    nodes = []
    try:
        for name, c in await node_clients(p):
            try:
                count = await c.dbsize()
                flags, config_error = None, None
                try:
                    cfg = await c.config_get("notify-keyspace-events")
                    flags = cfg.get("notify-keyspace-events", "")
                except Exception as exc:
                    config_error = safe_error(exc)
                nodes.append({"node": name, "keys": count, "flags": flags,
                    "notifications": notification_status(flags), "config_error": config_error, "ok": True})
            except Exception as exc:
                nodes.append({"node": name, "ok": False, "error": safe_error(exc)})
            finally:
                await c.aclose()
        complete = bool(nodes) and all(n["ok"] for n in nodes)
        old = telemetry.get(ident, {})
        total = sum(n.get("keys", 0) for n in nodes) if complete else old.get("keys")
        flags_status = [n.get("notifications", "unknown") for n in nodes]
        notifications = flags_status[0] if len(set(flags_status)) == 1 else "partial"
        t = {"id": ident, "keys": total, "complete": complete, "scope": "primary DB total" if p["cluster"] else f"DB {urlparse(p['url']).path.lstrip('/') or '0'} 전체",
            "updated_at": now() if complete else old.get("updated_at"), "sampled_at": now(),
            "nodes": nodes, "notifications": notifications, "observe": p["observe"],
            "subscriber": old.get("subscriber", "connecting" if p["observe"] else "off"),
            "observed_events": event_totals[ident]}
        telemetry[ident] = t
        series[ident].append({"time": now(), "keys": total, "events": event_totals[ident]})
    except Exception as exc:
        old = telemetry.get(ident, {})
        telemetry[ident] = old | {"id": ident, "complete": False, "error": safe_error(exc), "notifications": "unknown", "sampled_at": now()}


async def subscribe_node(p, name, c):
    ident = p["id"]
    # Pub/Sub must wait indefinitely when idle; command socket timeouts are inappropriate here.
    c.connection_pool.connection_kwargs["socket_timeout"] = None
    pub = c.pubsub()
    try:
        database = urlparse(p["url"]).path.lstrip("/") or "0"
        await pub.psubscribe(f"__keyspace@{database}__:*")
        telemetry.setdefault(ident, {})["subscriber"] = "connected"
        async for message in pub.listen():
            if message["type"] != "pmessage":
                continue
            key = message["channel"].split("__:", 1)[-1]
            event_totals[ident] += 1
            masked = hashlib.sha256(key.encode()).hexdigest()[:10]
            activity.appendleft({"id": uid(), "time": now(), "profile_id": ident, "node": name,
                "key": f"key:{masked}" if p["mask_keys"] else key[:200], "event": str(message["data"])[:80]})
    finally:
        await pub.aclose()
        await c.aclose()


async def observe(p):
    ident = p["id"]
    while True:
        children = []
        try:
            nodes = await node_clients(p)
            children = [asyncio.create_task(subscribe_node(p, name, c)) for name, c in nodes]
            # Periodic reconnect discovers changed cluster primary topology. Gaps are marked explicitly.
            done, _ = await asyncio.wait(children, timeout=60 if p["cluster"] else None, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            telemetry.setdefault(ident, {})["subscriber_error"] = safe_error(exc)
        finally:
            for task in children:
                task.cancel()
            await asyncio.gather(*children, return_exceptions=True)
            telemetry.setdefault(ident, {})["subscriber"] = "reconnecting; gap possible"
        await asyncio.sleep(2)


def get_watch(job):
    return next((w for w in objects("file-watch") if w["id"] == job["id"]), {"id": job["id"]})


def uses_file(job):
    return job["kind"]=="file-import" or job.get('source_mode') in sources.FILES


def input_path(file):
    if file.get('library'):
        if not os.getenv('IMPORT_DIR') or Path(file['name']).name!=file['name']:
            raise HTTPException(409,'No registered files')
        return Path(os.environ['IMPORT_DIR']) / file['name']
    return DATA/'files'/file['id']


def file_limit(file):
    return int(os.getenv("IMPORT_VOLUME_MIB","4096"))*1024**2 if file.get("library") else 100*1024**2


def file_status(job):
    if not uses_file(job):
        return None
    w = get_watch(job)
    if w.get("file_id") != job.get("file_id"):
        w = {}
    return {k: v for k, v in w.items() if k != "inspection"} | {"records": w.get("inspection", {}).get("records"),
        "count_note": w.get("inspection", {}).get("count_note"), "watch_enabled": job.get("watch_file", True)}


async def refresh_file(job, force=False):
    async with file_locks[job["id"]]:
        return await inspect_job_file(job, force)


async def inspect_job_file(job, force=False):
    w = get_watch(job)
    try:
        f = get("file", job.get("file_id", ""))
        path=input_path(f)
        info=metadata(path,file_limit(f))
        mode=job.get('source_mode')
        options={'type':'guided','configuration':job['import_config'],'mode':mode} if mode else job.get("options", {})
        if mode in ('json','jsonl'):
            options['array_keys']='length'
        if mode in ('csv','json','jsonl'):
            options['full_key_check']=True
        if mode and w.get('file_id') and w['file_id']!=f['id']:
            w={'id':job['id']}
        token = fingerprint(f["id"], info)
        previous = w.get("inspection", {})
        if mode and not force and w.get('invalid_input')==[token,parser_key(options)]:
            w['checked_at']=now()
            put('file-watch',w)
            return w
        w.pop('invalid_input',None)
        w.update(checked_at=now(), metadata=info, fingerprint=token, file_id=f["id"], name=f["name"], error=None)
        if w.get("candidate") != token and not force:
            w.update(candidate=token, stable=False)
            # A changed file must not display the previous version's record count.
            w["inspection"] = {}
            put("file-watch", w)
            return w
        if previous.get("fingerprint") != token or previous.get("parser_key") != parser_key(options):
            result = await asyncio.to_thread(inspect_file, path, info, options, f["name"], DATA/'files',file_limit(f))
            if mode:
                snapshot=DATA/'files'/result['snapshot_file']
                try:
                    stats=await imports.preview(mode,sources.Config(**job['import_config']),snapshot,
                                                inspect=True,validate=mode in ('csv','json','jsonl'))
                    result.update(records=stats.get('records'),count_note=None)
                    if 'array_key' in stats:
                        result['array_key']=stats['array_key']
                except Exception as exc:
                    snapshot.unlink(missing_ok=True)
                    w['invalid_input']=[token,parser_key(options)]
                    if isinstance(exc,ValueError): raise
                    raise ValueError(imports.INVALID) from exc
            if metadata(path,file_limit(f)) != info:
                (DATA/'files'/result['snapshot_file']).unlink(missing_ok=True)
                raise ValueError("파일 변경 중: 다음 조회에서 다시 확인합니다")
            previous = result | {"fingerprint": token, "metadata": info, "parser_key": parser_key(options)}
        w.update(inspection=previous, candidate=token, stable=True)
        if "attempted" not in w:
            # Upgrade baseline: never replay an old import merely because the server restarted.
            w["attempted"] = token
            w["armed"] = any(r["job_id"] == job["id"] and r["snapshot"].get("file_id") == job.get("file_id") for r in objects("run"))
        put("file-watch", w)
        return previous
    except (OSError, ValueError, HTTPException) as exc:
        w.update(checked_at=now(), error=str(exc) if isinstance(exc, ValueError) else "입력 파일이 없거나 접근할 수 없습니다", stable=False, inspection={})
        put("file-watch", w)
        return w


async def check_files_once():
    for job in objects("job"):
        if not uses_file(job):
            continue
        try:
            await refresh_file(job)
        except Exception:
            put("file-watch",get_watch(job)|{"stable":False,"error":imports.INVALID})
            continue
        w = get_watch(job)
        if not w.get("stable") or w.get("error") or not w.get("armed") or not job.get("watch_file", True) or w.get("attempted") == w.get("fingerprint"):
            continue
        if any(r["job_id"] == job["id"] and r["status"] in ACTIVE for r in objects("run")):
            continue
        try:
            if not capabilities.get("file-import", {}).get("available"):
                continue
            await queue_run(job["id"], automatic=True)
        except HTTPException as exc:
            if exc.status_code != 404:
                put("file-watch", get_watch(job) | {"error": str(exc.detail)})
        except (OSError, ValueError):
            put("file-watch", get_watch(job) | {"error": "파일 확인 중입니다. 다음 조회에서 다시 시도합니다"})


async def poll_files():
    while True:
        await check_files_once()
        await asyncio.sleep(2)

async def poll():
    while True:
        profiles = [secret_profile(p["id"]) for p in objects("profile")]
        await asyncio.gather(*(probe(p) for p in profiles), return_exceptions=True)
        current_profiles = {p["id"] for p in objects("profile")}
        for p in profiles:
            ident = p["id"]
            if ident not in current_profiles:
                telemetry.pop(ident, None)
                series.pop(ident, None)
                continue
            # A profile may have been edited while probing Redis.
            p = secret_profile(ident)
            if p.get('product') in {'mongodb',*adapters.CLOUD,*sources.JDBC}:continue
            if p["observe"] and (ident not in subscriber_tasks or subscriber_tasks[ident].done()):
                subscriber_tasks[ident] = asyncio.create_task(observe(p))
            elif not p["observe"]:
                task = subscriber_tasks.pop(ident, None)
                if task:
                    task.cancel()
                telemetry.setdefault(ident, {})["subscriber"] = "off"
        await asyncio.sleep(2)


async def discover():
    capabilities['mongo-import']={'available':True,'options':[],'help':'Managed MongoDB cursor, bounded JSONL chunks, atomic writes and resumable checkpoints.'}
    for kind in dict.fromkeys([*KINDS,"sync"]):
        p = await asyncio.create_subprocess_exec("riotx", "diff" if kind=="compare" else kind, "--help", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        output, _ = await p.communicate()
        help_text = output.decode(errors="replace")
        options = sorted(set(re.findall(r"--[a-z][a-z0-9-]*", help_text)))
        capabilities[kind] = {"available": adapters.help_supported(kind,help_text,p.returncode), "options": options, "help": help_text, "minimum_version":"2.0.0" if kind in {"sync","databricks-import"} else "1.15.1", "metrics": "--metrics" in options}


BLOCKED_OPTIONS = {"help", "version", "log-file", "termination-log", "metrics-port", "metrics-name", "metrics-prop", "var", "flushdb", "remove-source-keys", "delete-source", "offset-clear", "auto-enable-cdf", "insecure", "source-insecure", "target-insecure", "verify", "source-verify", "target-verify", "tls-verify", "source-tls-verify", "target-tls-verify"}
CONNECTION_OPTIONS = re.compile(r"^(source-|target-)?(pass|user|host|port|uri|socket|db|key|key-pass|cert|cacert|entra.*|tls|sni.*|cluster)$")


def build_command(job, run_id):
    kind = job["kind"]
    try:adapters.validate_job(job)
    except ValueError as exc:raise HTTPException(422,str(exc))
    if job.get('source_mode'):
        if not job.get('import_config'): raise HTTPException(422,'Missing import configuration.')
        cfg=sources.Config(**job['import_config'])
        try:
            imports.validate(job,cfg,secret_profile(job['target_id']),secret_profile(job['source_id']) if job.get('source_id') else None)
            if uses_file(job): get('file',job['file_id'])
        except ValueError as e: raise HTTPException(422,str(e))
        return ['workbench',kind,job['source_mode']],{}
    if is_managed(job):
        validate_managed(job)
        return ['workbench-managed',kind],os.environ.copy()
    native = adapters.cli(job)
    cap = capabilities.get(native if native!="diff" else "compare", {})
    if kind not in KINDS or not cap.get("available"):
        raise HTTPException(422, "포함 RIOTX에서 지원하지 않는 명령입니다")
    args, env = ["riotx", native], os.environ.copy()
    # Do not inherit host RIOT_* defaults into a reproducible saved job.
    env = {k: v for k, v in env.items() if not k.startswith(("RIOT_","WB_DATABRICKS_","DATABRICKS_"))}

    def connection(ident, prefix=""):
        p = secret_profile(ident)
        if p.get("product","redis") not in adapters.REDIS:raise HTTPException(422,"Redis endpoints are required for this command")
        if prefix:
            args.append(p["url"])
        else:
            args.extend(["--uri", p["url"]])
        for field in ["password", "username"]:
            if p.get(field):
                key = (prefix.upper() + "_" if prefix else "REDIS_") + ("PASS" if field == "password" else "USER")
                env["RIOT_" + key] = p[field]
        if p.get("cluster"):
            args.append("--" + (prefix + "-" if prefix else "") + "cluster")
        return p

    if kind in {"replicate", "compare", "stream-export", "pubsub"}:
        connection(job["source_id"], "source")
        connection(job["target_id"], "target")
    elif kind == "memcached-replicate":
        raise HTTPException(422, "Memcached는 별도 인증·연결 어댑터가 필요합니다. 현재 UI 실행은 지원하지 않습니다")
    else:
        ident = job["target_id"] if kind in {"file-import", "db-import", "stream-import", "gen", "faker", "elastic-import", "snowflake-import", "databricks-import", "redis-import"} else job["source_id"]
        if secret_profile(ident).get('product')=='mongodb':raise HTTPException(422,'MongoDB profiles require MongoDB import jobs')
        connection(ident)
    try:options = adapters.normalize_options(job)
    except ValueError as exc:raise HTTPException(422,str(exc))
    for name, value in options.items():
        if (name in BLOCKED_OPTIONS and not (native=="sync" and name=="verify")) or re.search(r"pass|secret|token", name) or CONNECTION_OPTIONS.fullmatch(name) or name.startswith("metrics") or f"--{name}" not in cap["options"]:
            raise HTTPException(422, f"지원하지 않거나 관리되는 옵션: {name}")
        if value is False or value is None or value == "":
            continue
        if value is True:
            args.append("--" + name)
        else:
            for val in value if isinstance(value, list) else [value]:
                args.append(f"--{name}={val}")
    if kind in adapters.CDC:
        try:
            cargs,cenv,_=adapters.cdc_arguments(job,secret_profile(job['source_id']) if job.get('source_id') else {})
        except ValueError as exc:raise HTTPException(422,str(exc))
        args.extend(cargs);env.update(cenv)
    positional = job.get("arguments", [])
    if len(positional) > 12 or any(not isinstance(v, str) or v.startswith("-") or len(v) > 10000 for v in positional):
        raise HTTPException(422, "위치 인자를 확인하세요")
    if kind == "file-import":
        f = get("file", job.get("file_id", ""))
        args.append(str(DATA / "files" / job.get("file_source", {}).get("snapshot_file", f["id"])))
    elif kind == "file-export":
        args.append(str(DATA / "files" / (run_id + ".json")))
    else:
        args.extend(positional)
    if kind in {"db-import", "db-export"} and not positional:
        raise HTTPException(422, "SQL 인자가 필요합니다")
    if "--metrics" in cap["options"]:
        args.extend(["--metrics", f"--metrics-name={run_id}"])
    if "--progress" in cap["options"]:
        args.append("--progress=LOG")
    command = job.get("redis_command")
    if command:
        if command not in {"hset", "json.set", "set", "xadd", "sadd", "lpush", "rpush", "zadd", "log"} or kind not in {"file-import", "db-import", "stream-import", "faker", "elastic-import"}:
            raise HTTPException(422, "지원하는 가져오기 하위 명령을 선택하세요")
        args.append(command)
        key = job.get("key_template", "")
        if key.startswith("-"):
            raise HTTPException(422, "키 템플릿이 옵션으로 시작할 수 없습니다")
        if key:
            args.append(key)
    if native in {'sync','pubsub'}:args.append('--info')
    return args, env


def endpoint_signature(job):
    # Store only a digest of routing information. Credential rotation is independent.
    routes = []
    for field in ('source_id', 'target_id'):
        if not job.get(field) or (field == 'source_id' and job.get('connector', {}).get('generated')):
            routes.append(None)
            continue
        p = secret_profile(job[field])
        routes.append([p.get('product', 'redis'), p['url'], bool(p.get('cluster')), p.get('connector', {}).get('http_path')])
    return hashlib.sha256(json.dumps(routes, sort_keys=True).encode()).hexdigest()


def check_cdc_checkpoint(job):
    previous = next((r for r in reversed(objects('run')) if r.get('job_id') == job.get('id')
                     and r['snapshot']['kind'] in adapters.CDC), None)
    if previous and previous['snapshot'].get('_endpoint_signature') != endpoint_signature(job):
        raise HTTPException(409, 'CDC checkpoint endpoint changed or is unknown. Save as a new CDC job for a fresh checkpoint.')


def verify_run_endpoints(job):
    if '_endpoint_signature' in job and job['_endpoint_signature'] != endpoint_signature(job):
        raise HTTPException(409, 'Run endpoints changed. Review the connection settings and start a new run.')


async def preflight(job):
    if job.get("inheritance_error"):
        raise HTTPException(422, job["inheritance_error"])
    if job.get("comparison_disabled"):
        raise HTTPException(422, "상위 복제 설정에서 비교가 비활성화되어 있습니다. 비교 방식을 QUICK 또는 FULL로 변경하세요")
    build_command(job, "validate")
    if job.get('source_mode'):
        try:
            await imports.target_check(secret_profile(job['target_id']),job['source_mode'],sources.Config(**job['import_config']))
        except ValueError as e: raise HTTPException(422,str(e))
        return
    if job['kind'] in adapters.CDC:
        check_cdc_checkpoint(job)
    if is_managed(job):
        source=secret_profile(job['source_id']);target=secret_profile(job['target_id'])
        await probe(source);await probe(target)
        if not telemetry[source['id']].get('complete') or not telemetry[target['id']].get('complete'):
            raise HTTPException(409,'Source or target connection is unavailable')
    def endpoint(ident):
        if not ident:
            return None
        u = urlparse(secret_profile(ident)["url"])
        return (u.scheme, u.hostname.lower(), u.port or 6379, int(u.path.lstrip("/") or "0"))
    if job["kind"] in {"replicate", "stream-export", "pubsub"} and endpoint(job["source_id"]) == endpoint(job["target_id"]):
        raise HTTPException(409, "소스와 타깃이 같은 Redis DB입니다. 다른 DB를 선택하세요")
    if job["kind"] in {"replicate", "stream-export"} and str(job.get("options", {}).get("mode", "SCAN")).upper() in {"LIVE", "LIVEONLY"}:
        p = secret_profile(job["source_id"])
        await probe(p)
        if telemetry[p["id"]].get("notifications") != "enabled":
            raise HTTPException(409, "LIVE 소스의 keyspace 알림이 꺼져 있거나 불충분/확인 불가입니다. 설정에서 확인·활성화하세요")
    if job['kind']=='stream-import' and 'count' in job.get('options',{}) and job.get('options_version')!='2.0.0':
        raise HTTPException(409,'Review the Stream count option for RIOTX 2.0 before executing')
    if adapters.engine(job)=='sync' and job.get('options',{}).get('key-type'):
        c=binary_client(secret_profile(job['source_id']))
        try:version=(await c.info('server')).get('redis_version','0')
        finally:await c.aclose()
        if int(version.split('.')[0])<6:raise HTTPException(422,'SCAN TYPE requires Redis 6 or later; remove the type filter')
    if job['kind']=='pubsub':
        # Conservative cycle prevention across configured bridges, including stopped jobs.
        def service(ident):
            # Redis Pub/Sub channels are shared across logical databases.
            return endpoint(ident)[1:3]
        edges=[(service(j['source_id']),service(j['target_id'])) for j in objects('job')
               if j['kind']=='pubsub' and j.get('id')!=job.get('id') and j.get('source_id') and j.get('target_id')]
        pending=[service(job['target_id'])];seen=set()
        while pending:
            node=pending.pop()
            if node==service(job['source_id']):raise HTTPException(409,'Pub/Sub bridge cycle is not allowed')
            if node in seen:continue
            seen.add(node);pending.extend(b for a,b in edges if a==node)
    for r in objects("run"):
        if r["status"] in ACTIVE:
            old = r["snapshot"]
            readonly = {"compare", "stats", "file-export", "db-export"}
            if old["kind"] not in readonly and job["kind"] not in readonly and endpoint(old.get("target_id")) and endpoint(old.get("target_id")) == endpoint(job.get("target_id")):
                # Conservative: disjoint pattern proofs are outside this first release.
                raise HTTPException(409, "같은 타깃을 사용하는 실행이 있습니다. 종료 후 실행하거나 별도 타깃 프로필을 사용하세요")


async def scrape_metrics(run_id, port):
    async with httpx.AsyncClient(timeout=2) as client:
        while True:
            try:
                response = await client.get(f"http://127.0.0.1:{port}/metrics")
                response.raise_for_status()
                samples = []
                for fam in text_string_to_metric_families(response.text):
                    for s in fam.samples:
                        if s.name.startswith(("riot", "spring_batch", "redis_batch")):
                            samples.append({"name": s.name, "labels": s.labels, "value": s.value if math.isfinite(s.value) else None})
                metrics[run_id] = {"captured_at": now(), "samples": samples, "available": True}
            except Exception:
                metrics[run_id] = metrics.get(run_id, {}) | {"available": False}
            await asyncio.sleep(2)


async def finish_target_check(run, forward, profiles):
    job = run['snapshot']
    reverse = {'status':'INCOMPLETE', 'started_at':now()}
    forward['target_check'] = reverse
    if forward['status'] not in {'SAME','DIFFERENT','EMPTY'}:
        reverse['reason'] = 'forward'
    elif any(job.get('options', {}).get(k) for k in ('key-proc','mem-limit','skip','stream-prune','dry-run')):
        reverse.update(status='UNSUPPORTED', reason='scope')
    else:
        put('run', get('run', run['id']) | {'comparison_result':forward,'exit_code':run['exit_code']})
        try:
            await target_keys.inspect_target(*profiles, job['options'], cipher, reverse)
        except (ValueError, TypeError, StopIteration, RuntimeError) as exc:
            reverse.update(status='INCOMPLETE', reason='scope')
            add_log(run['id'], safe_error(exc), 'WARN')
        except Exception as exc:
            reverse.update(status='INCOMPLETE', reason='read-error')
            add_log(run['id'], safe_error(exc), 'WARN')
        finally:
            reverse['ended_at'] = now()
            put('run', get('run', run['id']) | {'comparison_result':forward,'exit_code':run['exit_code']})
    reverse['ended_at'] = now()


async def execute_run(run):
    ident = run["id"]
    collector = None
    port = None
    try:
        async with semaphore:
            run = get("run", ident)
            if run["status"] != "QUEUED":
                return
            run.update(status="STARTING", started_at=now())
            put("run", run)
            verify_run_endpoints(run['snapshot'])
            if run.get('resume_endpoints') and run['resume_endpoints'] != endpoint_signature(run['snapshot']):
                raise HTTPException(409,'Resume settings or connection changed')
            if run['snapshot'].get('source_mode'):
                await execute_import(run)
                return
            if is_managed(run['snapshot']):
                await execute_managed(run)
                return
            job = run['snapshot']
            reverse_profiles = ((secret_profile(job['source_id']), secret_profile(job['target_id']))
                                if job['kind']=='compare' and job.get('check_target_keys') else None)
            args, env = build_command(job, ident)
            port = next(n for n in range(9200, 9300) if n not in reserved_ports) if "--metrics" in args else None
            if port is not None:reserved_ports.add(port)
            if "--metrics" in args:
                args.insert(2, f"--metrics-port={port}")
            add_log(ident, "RIOTX 프로세스 시작: " + ("riotx pubsub [managed channel scope]" if run["snapshot"]["kind"]=="pubsub" else " ".join(args)))
            execution_args = ['java','-cp','/app/reactive-adapter:/opt/riotx/lib/*','WorkbenchRiotx',*args[1:]] if adapters.cli(run['snapshot']) in {'sync','pubsub'} else args
            proc = await asyncio.create_subprocess_exec(*execution_args, env=env, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT, start_new_session=True)
            processes[ident] = (proc, port)
            run.update(status="RUNNING", pid=proc.pid, metrics_port=port, progress=adapters.progress_initial(run["snapshot"]))
            put("run", run)
            collector = asyncio.create_task(scrape_metrics(ident, port)) if port is not None else None
            comparison_evidence={}
            last_progress_save=time.monotonic()
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                msg = line.decode(errors="replace").strip()
                if msg:
                    if run['snapshot']['kind']=='compare':comparison_evidence=comparison_results.observe(comparison_evidence,redact(msg))
                    level="ERROR" if "ERROR" in msg else "WARN" if "WARN" in msg else "INFO"
                    run['progress']=adapters.observe_line(run['progress'],redact(msg))
                    if run['snapshot']['kind']=='pubsub':
                        masked=any(secret_profile(run['snapshot'][k]).get('mask_keys',True)for k in ['source_id','target_id'])
                        msg=adapters.mask_pubsub(redact(msg),masked);run['progress']['last_event']=msg
                    if time.monotonic()-last_progress_save>=1:
                        saved=get('run',ident);saved['progress']=run['progress'];put('run',saved);last_progress_save=time.monotonic()
                    add_log(ident, msg, level, origin="riotx")
            code = await proc.wait()
            final_progress=run['progress'];run = get("run", ident);run['progress']=final_progress
            cancelled = run["status"] == "CANCELLING"
            run.update(status="CANCELLED" if cancelled else "SUCCEEDED" if code == 0 else "FAILED", exit_code=code,
                ended_at=now(), validation="NOT_RUN")
            if run['snapshot']['kind']=='compare':
                forward = comparison_results.verdict(run, comparison_evidence)
                if reverse_profiles and not cancelled:
                    # The native process has exited. Cancellation now targets the async scan.
                    processes.pop(ident, None)
                    await finish_target_check(run, forward, reverse_profiles)
                    run['ended_at'] = now()
                run['comparison_result'] = forward
            if run["snapshot"]["kind"] == "file-export" and code == 0:
                run["artifact"] = ident + ".json"
            put("run", run)
            note = "비교 범위와 상세 결과는 위 RIOTX 출력을 확인하세요" if run["snapshot"]["kind"] == "compare" else "데이터 검증은 결과 비교 메뉴에서 실행하세요"
            add_log(ident, f"프로세스 종료: {run['status']} / exit {code}. {note}")
    except asyncio.CancelledError:
        proc = processes.get(ident, (None,))[0]
        if proc and proc.returncode is None:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(proc.wait(), 8)
            except asyncio.TimeoutError:
                os.killpg(proc.pid, signal.SIGKILL)
                await proc.wait()
        r = get("run", ident)
        if r["status"] in ACTIVE:
            put("run", r | {"status": "UNKNOWN", "ended_at": now()})
        raise
    except Exception as exc:
        proc = processes.get(ident, (None,))[0]
        if proc and proc.returncode is None:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except asyncio.TimeoutError:
                os.killpg(proc.pid, signal.SIGKILL)
                await proc.wait()
        put("run", get("run", ident) | {"status": "FAILED", "ended_at": now()})
        add_log(ident, safe_error(exc), "ERROR")
    finally:
        if collector:
            collector.cancel()
        processes.pop(ident, None)
        if port is not None:
            reserved_ports.discard(port)


async def check_release():
    global latest_release
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as c:
            response = await c.get(RUNTIME["release_api"], headers={"Accept": "application/vnd.github+json", "User-Agent": "RIOTX-Workbench"})
            response.raise_for_status()
            r = response.json()
            v = r["tag_name"].lstrip("v")
            if not re.fullmatch(r"\d+\.\d+\.\d+", v) or r.get("prerelease") or r.get("draft"):
                raise ValueError("unstable release")
            latest_release = {"status": "checked", "version": v, "checked_at": now(),
                "update_available": tuple(map(int, v.split("."))) > tuple(map(int, RUNTIME["version"].split("."))),
                "url": f"https://github.com/redis/riotx-dist/releases/tag/v{v}"}
            put("setting", {"id": "release", **latest_release})
    except Exception as exc:
        latest_release = latest_release | {"status": "unavailable", "attempted_at": now(), "error": type(exc).__name__}
    return latest_release


async def release_watch():
    while True:
        await check_release()
        await asyncio.sleep(21600)


def seed():
    if os.getenv("DEMO_ENABLED") != "true" or objects("job", include_deleted=True):
        return
    src = save_profile({"name": "데모 소스", "url": os.getenv("DEMO_SOURCE", "redis://source:6379/0"), "username": "", "password": "", "cluster": False, "observe": True, "mask_keys": True})
    dst = save_profile({"name": "데모 타깃", "url": os.getenv("DEMO_TARGET", "redis://target:6379/0"), "username": "", "password": "", "cluster": False, "observe": True, "mask_keys": True})
    j = Job(name="실시간 복제", workspace="데모 데이터 이전", source_id=src["id"], target_id=dst["id"], options={"mode": "LIVE", "key-pattern": "workbench:demo:*", "struct": True, "batch": 50, "threads": 1}).model_dump()
    put("job", j | {"id": uid(), "revision": 1, "created_at": now()})
    put("job", Job(name="결과 비교", workspace="데모 데이터 이전", kind="compare", source_id=src["id"], target_id=dst["id"], options={"key-pattern": "workbench:demo:*"}).model_dump() | {"id": uid(), "revision": 1, "created_at": now()})


@asynccontextmanager
async def lifespan(app):
    setup_store()
    version_process = await asyncio.create_subprocess_exec("riotx", "--version", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    version_output, _ = await version_process.communicate()
    actual = re.search(r"riotx (\d+\.\d+\.\d+)", version_output.decode(errors="replace"))
    if version_process.returncode or not actual or actual[1] != RUNTIME["version"]:
        raise RuntimeError("Bundled RIOTX does not match the verified runtime manifest")
    for r in objects("run"):
        if r["status"] in ACTIVE:
            put("run", r | {"status": "UNKNOWN", "ended_at": now()})
            if r.get("engine")=="workbench-managed":audit_for(r["id"]).recover_pending()
    seed()
    bind_comparisons()
    discovery = asyncio.create_task(discover())
    polling = asyncio.create_task(poll())
    file_polling = asyncio.create_task(poll_files())
    updates = asyncio.create_task(release_watch())
    yield
    tasks = [discovery, polling, file_polling, updates, *subscriber_tasks.values(), *run_tasks.values()]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    db.close()


app = FastAPI(title="RIOTX Workbench", version=RUNTIME["workbench_version"], lifespan=lifespan)


@app.exception_handler(HTTPException)
async def localized_http_error(request, exc):
    return JSONResponse({"detail": translate(exc.detail, language(request.headers.get("accept-language")))},
                        status_code=exc.status_code, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def localized_validation_error(request, exc):
    response = await request_validation_exception_handler(request, exc)
    body = json.loads(response.body)
    lang = language(request.headers.get("accept-language"))
    # Keep validation inputs and field paths unchanged; only translate owned messages.
    for error in body.get("detail", []):
        if isinstance(error.get('input'),(dict,list)) or 'password' in error.get('loc',[]):
            error.pop('input',None)
        error["msg"] = translate(error["msg"], lang)
        if isinstance(error.get("ctx", {}).get("error"), str):
            error["ctx"]["error"] = translate(error["ctx"]["error"], lang)
    return JSONResponse(body, status_code=response.status_code)


@app.middleware("http")
async def protection(request, call_next):
    if request.url.path.startswith("/api"):
        token = os.getenv("WORKBENCH_TOKEN", "")
        if token and request.url.path != "/api/health":
            supplied = request.headers.get("authorization", "").removeprefix("Bearer ")
            if not secrets.compare_digest(supplied, token):
                return JSONResponse({"detail": translate("접근 토큰이 필요합니다", language(request.headers.get("accept-language")))}, status_code=401)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if origin and urlparse(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": translate("교차 사이트 변경 요청 거부", language(request.headers.get("accept-language")))}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


class IngestDefaults(BaseModel):
    bloom_enabled: bool = True
    bloom_capacity: int = Field(default=1000000,ge=100,le=100000000)
    bloom_error_rate: float = Field(default=0.001,ge=0.000001,le=0.1)
    chunk_mib: int = Field(default=32,ge=1,le=64)
    max_document_mib: int = Field(default=64,ge=1,le=64)
    retention_days: int = Field(default=7,ge=1,le=90)
    record_key_names: bool = False


def ingest_defaults():
    stored=objects('ingest-defaults')
    return IngestDefaults(**(stored[0] if stored else {}))


def ingest_settings(job):
    settings=ingest_defaults().model_dump()
    settings['record_key_names']=bool(settings['record_key_names'] and not secret_profile(job['target_id']).get('mask_keys',True))
    settings['scope']=job['ingest'].get('key_prefix') or job['options'].get('key-pattern','*')
    return settings


def is_managed(job):
    return job.get('kind')=='mongo-import' or job.get('kind')=='replicate' and adapters.engine(job)=='managed'


def validate_managed(job):
    source=secret_profile(job.get('source_id',''));target=secret_profile(job.get('target_id',''))
    if target.get('product','redis') not in adapters.REDIS:raise HTTPException(422,'The target must be Redis')
    if target.get('deployment')=='active-active':raise HTTPException(422,'Managed writes do not support Active-Active targets')
    if source['id']==target['id'] or source['url']==target['url']:raise HTTPException(422,'Source and target must be different')
    if job['kind']=='mongo-import':
        if source.get('product')!='mongodb':raise HTTPException(422,'Choose a MongoDB source profile')
        opts=job.get('ingest',{})
        if not opts.get('database') or not opts.get('collection'):raise HTTPException(422,'MongoDB database and collection are required')
        if opts.get('filter_invalid'):raise HTTPException(422,'Invalid MongoDB filter JSON')
        if not isinstance(opts.get('filter',{}),dict):raise HTTPException(422,'MongoDB filter must be an object')
        try:validate_filter(opts.get('filter',{}))
        except ValueError as exc:raise HTTPException(422,str(exc))
        if opts.get('storage','json') not in {'json','string'}:raise HTTPException(422,'Choose JSON or String storage')
        if opts.get('bson_mode','canonical') not in {'canonical','relaxed'}:raise HTTPException(422,'Choose canonical or relaxed BSON conversion')
        fields=opts.get('fields',[])
        if not isinstance(fields,list) or any(not isinstance(f,str) or not f or f.startswith('$') for f in fields):raise HTTPException(422,'Projection fields must be a list of field names')
        ttl=opts.get('ttl_seconds',0)
        if not isinstance(ttl,int) or isinstance(ttl,bool) or not 0<=ttl<=315360000:raise HTTPException(422,'Invalid document TTL')
        prefix=opts.get('key_prefix','')
        if not isinstance(prefix,str) or len(prefix)>200 or prefix.startswith('wb:dedup:'):raise HTTPException(422,'Invalid key prefix')
        if job.get('options') or job.get('arguments'):raise HTTPException(422,'MongoDB settings belong in the MongoDB form')
    else:
        if source.get('product','redis') not in adapters.REDIS:raise HTTPException(422,'Redis replication requires a Redis source')
        opts=job.get('options',{});mode=str(opts.get('mode','SCAN')).upper()
        if mode not in {'SCAN','LIVE','LIVEONLY'}:raise HTTPException(422,'Invalid managed replication mode')
        if mode!='SCAN' and job.get('duplicate_policy')=='skip':raise HTTPException(422,'LIVE replication must update existing keys; use observe policy')
        supported={'mode','key-pattern','key-type','scan-count','no-ttl','compare','ttl-tolerance','batch','threads','struct'}
        if set(opts)-supported or opts.get('struct') or job.get('arguments'):
            raise HTTPException(422,'Managed replication uses bounded DUMP/RESTORE; disable struct and unsupported native options')
        if not isinstance(opts.get('key-pattern','*'),str):raise HTTPException(422,'Key pattern must be a string')
        if not isinstance(opts.get('scan-count',200),int) or not 1<=opts.get('scan-count',200)<=10000:raise HTTPException(422,'Invalid scan count')


def audit_for(ident):
    r=get('run',ident)
    settings=r['snapshot'].get('_ingest_settings',{})
    audit=Audit(db,cipher,ident,record_names=settings.get('record_key_names',False),retention_days=settings.get('retention_days',7))
    audit.prune()
    return audit


async def execute_managed(run):
    ident=run['id'];job=run['snapshot'];settings=job['_ingest_settings']
    run.update(status='RUNNING',engine='workbench-managed',audit_status={'phase':'starting'})
    put('run',run)
    audit=audit_for(ident);audit.prune();audit.recover_pending()
    def status(**fields):
        r=get('run',ident);r['audit_status']=r.get('audit_status',{})|fields;put('run',r)
    add_log(ident,'Managed worker started; duplicate decisions are recorded separately')
    try:
        if job['kind']=='mongo-import':
            await import_mongo(secret_profile(job['source_id']),secret_profile(job['target_id']),job,settings,audit,status,DATA/'ingest'/ident)
        else:
            await managed_replicate(secret_profile(job['source_id']),secret_profile(job['target_id']),job,settings,audit,status)
        r=get('run',ident)
        put('run',r|{'status':'SUCCEEDED','exit_code':0,'ended_at':now(),'validation':'NOT_RUN'})
        add_log(ident,'Managed worker completed; inspect audit events and comparison results')
    except BaseException as exc:
        cause=exc
        while isinstance(cause,BaseExceptionGroup) and cause.exceptions:cause=cause.exceptions[0]
        if isinstance(cause,(ValueError,OSError)) and str(cause) in CATALOG.values():
            add_log(ident,str(cause),'ERROR')
        audit.recover_pending()
        status(phase='interrupted')
        raise


@app.get('/api/ingest/defaults')
async def get_ingest_defaults():
    return ingest_defaults().model_dump()


@app.put('/api/ingest/defaults')
async def save_ingest_defaults(body: IngestDefaults):
    return put('ingest-defaults',body.model_dump()|{'id':'global'})


@app.get('/api/runs/{ident}/audit/summary')
async def audit_summary(ident: str):
    r=get('run',ident)
    return audit_for(ident).summary()|{'status':r.get('audit_status',{}),'retention_days':r['snapshot'].get('_ingest_settings',{}).get('retention_days',7)}


@app.get('/api/runs/{ident}/audit/keys')
async def audit_keys(ident: str,after: int=0,limit: int=50):
    return audit_for(ident).keys(max(0,after),max(1,min(limit,100)))


@app.get('/api/runs/{ident}/audit/events')
async def audit_events(ident: str,after: int=0,limit: int=100,event_id: str|None=None,outcome: str|None=None,latest: bool=False):
    return audit_for(ident).events(max(0,after),max(1,min(limit,200)),event_id,outcome,latest)


@app.post('/api/runs/{ident}/resume')
async def resume_ingest(ident: str):
    r=get('run',ident)
    if r['status'] in ACTIVE or r['snapshot']['kind']!='mongo-import':raise HTTPException(409,'Only an interrupted MongoDB batch can be resumed')
    if r['status']=='SUCCEEDED':raise HTTPException(409,'This import already completed')
    j=resolve_job(get('job',r['job_id']))
    saved = {k:v for k,v in r['snapshot'].items() if not k.startswith('_')}
    # Compare the settings that define this import. Display names and later model
    # defaults are not part of the saved Mongo cursor or Redis mapping.
    resume_fields = ('kind','source_id','target_id','ingest','duplicate_policy','options')
    verify_run_endpoints(r['snapshot'])
    if any(j.get(k) != saved.get(k) for k in resume_fields):raise HTTPException(409,'Job settings changed; create a new run')
    await preflight(j)
    if resolve_job(get('job',r['job_id']))!=j:raise HTTPException(409,'Job settings changed during validation')
    r=get('run',ident)
    if r['status'] in ACTIVE:raise HTTPException(409,'This run is already active')
    snapshot = r['snapshot']
    verify_run_endpoints(snapshot)
    if '_endpoint_signature' not in snapshot:
        manifest = DATA/'ingest'/ident/'manifest.json'
        if manifest.exists():
            expected = manifest_signature(secret_profile(j['source_id']),secret_profile(j['target_id']),
                                          snapshot['ingest'],snapshot['_ingest_settings'])
            if json.loads(manifest.read_text()).get('signature') != expected:
                raise HTTPException(409,'Resume settings or connection changed')
        # Bind legacy queue execution too, preserving the historical snapshot.
        r['resume_endpoints'] = endpoint_signature(j)
    r.update(status='QUEUED',ended_at=None,exit_code=None,resumed_at=now())
    put('run',r);run_tasks[ident]=asyncio.create_task(execute_run(r))
    return r


@app.get("/api/health")
async def health():
    return {"status": "ok", "workbench": RUNTIME["workbench_version"], "riotx": RUNTIME["version"], "capabilities_ready": all(k in capabilities for k in [*KINDS,'sync'])}


comparison_cache = {}


def public_run(run):
    if run['snapshot']['kind']!='compare':return run
    if run.get('comparison_result'):
        result = run['comparison_result']
        if result['status'] == 'SAME' and (not result.get('matching') or result['matching'] != result.get('source_total')):
            result = result | {'status':'UNDETERMINED'}
        reverse = result.get('target_check')
        if reverse and not reverse.get('masked', True) and reverse.get('samples'):
            # Only disclose opt-in names while both connections still allow it.
            try:
                masked = any(secret_profile(run['snapshot'][k]).get('mask_keys', True) for k in ('source_id','target_id'))
            except HTTPException:
                masked = True
            samples = [] if masked else [target_keys.sample_name(cipher.decrypt(v.encode())) for v in reverse['samples']]
            result = result | {'target_check':reverse | {'samples':samples,'masked':masked}}
        overall = comparison_results.overall_status(result)
        if run['status'] in ACTIVE:
            overall = 'PENDING'
        if run['status'] in {'CANCELLED','UNKNOWN'}:
            overall = 'INCOMPLETE'
        return run | {'comparison_result':result | {'overall_status':overall}}
    if run['status'] in ACTIVE:return run | {'comparison_result':comparison_results.verdict(run)}
    key=(run['id'],run['status'],run.get('exit_code'),run.get('ended_at'))
    if key not in comparison_cache:
        entries=[json.loads(row['body']) for row in db.execute('SELECT body FROM logs WHERE run=? ORDER BY seq',(run['id'],))]
        if len(comparison_cache)>=512:comparison_cache.clear()
        comparison_cache[key]=comparison_results.from_logs(run,entries)
    return run | {'comparison_result':comparison_cache[key]}


@app.get("/api/state")
async def state():
    runs = objects('run')
    recent = {r['id'] for r in [r for r in runs if r['status'] not in ACTIVE][-200:]}
    return {"jobs": [resolve_job(j) | {"source_status": file_status(j)} for j in objects("job")], "runs": [public_run(r) for r in runs if r["status"] in ACTIVE or r["id"] in recent], "profiles": [public_profile(p["id"]) for p in objects("profile")],
        "telemetry": telemetry, "activity": list(activity)[:150], "series": dict(series), "metrics": metrics,
        "deletions": [d for d in objects("deletion") if not d.get("restored_at")],
        "files": objects("file"), "runtime": RUNTIME, "release": latest_release, "max_runs": MAX_RUNS, "ingest_defaults": ingest_defaults().model_dump(),
        "capabilities_ready": all(k in capabilities for k in [*KINDS,"sync"]), "demo_enabled": os.getenv("DEMO_ENABLED") == "true", "time": now()}


@app.get("/api/capabilities")
async def caps():
    return capabilities


@app.get("/api/about")
async def about():
    return {"runtime": RUNTIME, "release": latest_release,
        "dependencies": {name: importlib.metadata.version(name) for name in ["fastapi", "uvicorn", "redis", "httpx", "cryptography", "prometheus-client", "pymongo"]},
        "python": os.sys.version.split()[0], "java": "Eclipse Temurin JRE 21", "frontend": "React 19 · Vite 6 · Phosphor Icons · Recharts",
        "storage": "SQLite WAL / encrypted profiles / persistent Docker volume", "build": RUNTIME["workbench_version"],
        "limitations": ["Pub/Sub 알림은 유실될 수 있으며 감사 로그가 아닙니다", "키 수 일치는 데이터 일치를 보장하지 않습니다", "Cluster 관측은 primary 노드에 직접 접근할 수 있어야 합니다", "Memcached 실행은 연결 어댑터 미지원", "SQL·SpEL은 신뢰할 수 있는 운영자만 사용하세요"]}


@app.post("/api/about/check-updates")
async def updates():
    return await check_release()



async def checked_catalog(p,cfg,action):
    if p.get('product') not in sources.JDBC:
        raise HTTPException(422,'Select a valid source connection.')
    try:
        cfg.validate_mapping('jdbc',False)
        return await sources.catalog(p,cfg,action)
    except ValueError as exc:
        raise HTTPException(422,str(exc))


@app.post('/api/profiles/test')
async def test_profile(body:Profile,ident:str=''):
    p=body.model_dump()
    if body.product in adapters.REDIS:
        p["password"] = redis_password(body, secret_profile(ident) if ident else None)
        return {"ok": True, "verification": await check_redis_connection(p)}
    if ident and body.password is None:
        old=secret_profile(ident)
        if (old['url'],old['product'])!=(p['url'],p['product']):
            raise HTTPException(422,'Re-enter the password for a changed endpoint.')
        p['password']=old.get('password')
    return await checked_catalog(p,sources.Config(),'test')


@app.get('/api/profiles/{ident}/catalog')
async def profile_catalog(ident:str,namespace:str='',table:str='',
                          database:str=Query('', max_length=128, pattern=r'^[a-zA-Z0-9_-]*$')):
    cfg = sources.Config(namespace=namespace, table=table, db_name=database)
    return await checked_catalog(secret_profile(ident), cfg, 'catalog')


@app.get('/api/imports/library')
async def import_library():
    root=os.getenv('IMPORT_DIR')
    if not root or not Path(root).is_dir(): return []
    return sorted(p.name for p in Path(root).iterdir() if not p.name.startswith('.') and not p.is_symlink() and p.is_file())


@app.post('/api/imports/library')
async def register_input(body:dict):
    name=body.get('name')
    if not isinstance(name,str) or name not in await import_library(): raise HTTPException(404,'Item not found')
    for item in objects('file'):
        if item.get('library') and item['name']==name: return item
    f={'id':uid(),'library':True,'name':name,'created_at':now(),'updated_at':now()}
    try: info=metadata(input_path(f),file_limit(f))
    except (OSError,ValueError): raise HTTPException(422,imports.INVALID)
    return put('file',f|{'size':info['size']})


json_scans = asyncio.Semaphore(2)


async def check_json_source(job, version='', *, report=False, export=None, reveal=False):
    """Validate the exact input version without touching the destination."""
    mode=job.get('source_mode')
    if mode not in ('csv','json','jsonl') or not job.get('import_config'):
        if report:
            raise HTTPException(422, 'Select CSV, JSON or JSON Lines input.')
        return
    f=get('file',job['file_id'])
    cfg=sources.Config(**job['import_config'])
    path=input_path(f)
    masked=not (reveal and job.get('target_id') and not secret_profile(job['target_id']).get('mask_keys',True))
    try:
        async with json_scans:
            before=metadata(path,file_limit(f))
            token=fingerprint(f['id'],before)
            if version and version!=token:
                raise HTTPException(409,'Input changed. Preview again.')
            if report:
                result=await asyncio.to_thread(json_keys.scan,path,mode,cfg,masked=masked,export=export)
            else:
                await imports.preview(mode,cfg,path,validate=True)
            if metadata(path,file_limit(f))!=before:
                raise HTTPException(409,'Input changed. Preview again.')
            if report:
                return result | {'version':token}
    except imports.FORMAT_ERRORS as exc:
        raise HTTPException(422,imports.INVALID) from exc
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


@app.post('/api/imports/file-keys')
@app.post('/api/imports/json-keys')
async def json_key_report(body:Job, version:str='', download:bool=False, reveal:bool=False):
    headers={'Cache-Control':'no-store'}
    export=tempfile.TemporaryFile() if download else None
    try:
        result=await check_json_source(body.model_dump(),version,report=True,export=export,reveal=reveal)
        if export is None:
            return JSONResponse(result,headers=headers)
        headers['Content-Disposition']='attachment; filename="file-key-issues.csv"'
        return StreamingResponse(iter(lambda:export.read(65536),b''),media_type='text/csv',
                                 headers=headers,background=BackgroundTask(export.close))
    except BaseException:
        if export is not None:
            export.close()
        raise


@app.post('/api/imports/preview')
async def preview_import(body:Job,validate:bool=False,metadata_only:bool=False):
    mode=body.source_mode
    cfg=body.import_config
    if mode not in sources.MODES or not cfg: raise HTTPException(422,'Missing import configuration.')
    path=profile=target=None
    if mode in sources.FILES:
        f=get('file',body.file_id)
        path=input_path(f)
    else:
        profile=secret_profile(body.source_id)
        if profile.get('product','redis') not in (sources.JDBC if mode=='jdbc' else adapters.REDIS):
            raise HTTPException(422,'Select a valid source connection.')
    if body.target_id: target=secret_profile(body.target_id)
    try:
        if validate:
            if not target: raise ValueError('The target must be Redis')
            imports.validate(body.model_dump(),cfg,target,profile)
            await imports.target_check(target,mode,cfg)
        if mode=='redis_stream' and not cfg.stream: raise ValueError('Enter the stream key.')
        if path: before=metadata(path,file_limit(f))
        if metadata_only and mode=='sqlite' and not validate:
            cfg.validate_mapping(mode, False)
            result = await asyncio.to_thread(sources.sqlite_info, path, cfg, metadata_only=True)
        else:
            result=await imports.preview(mode,cfg,path,profile,not target or target.get('mask_keys',True),validate=validate)
        if path:
            if metadata(path,file_limit(f))!=before: raise HTTPException(409,'Input changed. Preview again.')
            result['version']=fingerprint(f['id'],before)
        # Samples are transient, never included in a saved job or logs.
        rows=result.pop('rows',[])
        result['rows']=[]
        if mode in ('csv','json','jsonl'):
            result['row_numbers']=[]
        for number,sample in enumerate(rows[:20],1):
            if len(json.dumps(sample,ensure_ascii=False))>8192:
                result['truncated']=True
                if mode not in ('json','jsonl'): continue
                sample=json_import.compact_sample(sample)
                if len(json.dumps(sample,ensure_ascii=False))>8192: continue
            result['rows'].append(sample)
            if 'row_numbers' in result:
                result['row_numbers'].append(number)
        return JSONResponse(result,headers={'Cache-Control':'no-store'})
    except imports.FORMAT_ERRORS as exc: raise HTTPException(422,imports.INVALID) from exc
    except ValueError as exc: raise HTTPException(422,str(exc))
    except redis.RedisError: raise HTTPException(422,'Source or target connection is unavailable')


async def execute_import(run):
    ident=run['id']
    job=run['snapshot']
    mode=job['source_mode']
    start=time.monotonic()
    summary={'phase':'validate','records':job.get('file_source',{}).get('records')}
    cfg=sources.Config(**job['import_config'])
    literal=json_import.literal_writer(mode,cfg,job.get('file_source'))
    engine={'rdb':'workbench-managed','stream_file':'stream-replay'}.get(mode,'riotx')
    if mode in ('jdbc','sqlite') and cfg.db_types:
        engine='workbench-db'
    elif literal:
        engine='workbench-csv' if mode=='csv' else 'workbench-json'
    put('run',run|{'status':'RUNNING','engine':engine,
                   'import_status':summary})
    def log(msg): add_log(ident,msg)
    def status(**values):
        if values.get('phase') and summary['phase']!=values['phase']:
            log('Import · '+values['phase'])
        summary.update(values)
        if 'processed' in summary:
            summary['rate']=round(summary['processed']/max(.01,time.monotonic()-start),1)
        put('run',get('run',ident)|{'import_status':summary})
    audit=audit_for(ident) if mode=='rdb' else None
    try:
        await imports.run(job,secret_profile(job['source_id']) if job.get('source_id') else None,
                          secret_profile(job['target_id']),DATA/'files',audit,status,log)
    except BaseException as exc:
        if audit: audit.recover_pending()
        status(phase='interrupted',partial=summary['phase'] not in ('validate','read'))
        if isinstance(exc,asyncio.CancelledError): raise
        detail=str(exc) if isinstance(exc,ValueError) and not isinstance(exc,imports.FORMAT_ERRORS) else imports.INVALID
        add_log(ident,detail,'ERROR')
        put('run',get('run',ident)|{'status':'FAILED','ended_at':now()})
        return
    status(phase='complete')
    put('run',get('run',ident)|{'status':'SUCCEEDED','ended_at':now(),'exit_code':0})



@app.post("/api/profiles")
async def create_profile(body: Profile):
    if body.product in sources.JDBC:
        await test_profile(body)
    p = body.model_dump() | {"password": body.password or ""}
    result = {}
    if body.product in adapters.REDIS:
        result["verification"] = await check_redis_connection(p)
    return save_profile(p) | result


@app.put("/api/profiles/{ident}")
async def update_profile(ident: str, body: Profile):
    old = secret_profile(ident)
    p = body.model_dump() | {"id": ident}
    result = {}
    if body.product in sources.JDBC: await test_profile(body,ident)
    if old.get('product') in sources.JDBC and body.product!=old['product'] and body.password is None:
        raise HTTPException(422,'Re-enter the password for a changed endpoint.')
    if body.product in adapters.REDIS:
        p["password"] = redis_password(body, old)
        result["verification"] = await check_redis_connection(p)
        if secret_profile(ident) != old:
            raise HTTPException(409, "검사 중 연결 설정이 변경됐습니다. 연결을 다시 선택하세요.")
    elif body.password is None:
        p["password"] = old.get("password", "")
    saved = save_profile(p)
    task = subscriber_tasks.pop(ident, None)
    if task:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    return saved | result


@app.delete("/api/profiles/{ident}")
async def delete_profile(ident: str):
    get("profile", ident)
    # Check execution snapshots, including queued runs and jobs edited since launch.
    if any(r["status"] in ACTIVE and ident in
           (r["snapshot"].get("source_id"), r["snapshot"].get("target_id"))
           for r in objects("run")):
        raise HTTPException(409, "이 연결을 사용하는 실행이 진행 중이거나 대기 중입니다. 실행을 종료한 뒤 삭제하세요")
    changed = []
    # No await before commit: a concurrent submission cannot retain this profile.
    with db:
        for job in objects("job", include_deleted=True):
            fields = [key for key in ("source_id", "target_id") if job.get(key) == ident]
            if not fields:
                continue
            job.update({key: "" for key in fields})
            job["revision"] = job.get("revision", 0) + 1
            db.execute("UPDATE objects SET body=? WHERE kind='job' AND id=?",
                       (json.dumps(job, ensure_ascii=False), job["id"]))
            changed.append(job["id"])
        db.execute("DELETE FROM objects WHERE kind='profile' AND id=?", (ident,))
    task = subscriber_tasks.pop(ident, None)
    if task:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    telemetry.pop(ident, None)
    series.pop(ident, None)
    event_totals.pop(ident, None)
    return {"deleted_id": ident, "updated_jobs": changed}


@app.post("/api/profiles/{ident}/probe")
async def probe_endpoint(ident: str):
    p=secret_profile(ident)
    if p.get('product') in sources.JDBC:
        return await checked_catalog(p,sources.Config(),'test')
    await probe(p)
    return telemetry[ident]


class NotificationChange(BaseModel):
    enabled: bool
    allow_server_change: bool = False
    expected: dict[str, str | None]


@app.post("/api/profiles/{ident}/notifications")
async def change_notifications(ident: str, body: NotificationChange):
    if secret_profile(ident).get('product','redis') not in adapters.REDIS:
        raise HTTPException(422,'Keyspace notifications require a Redis profile')
    if not body.allow_server_change:
        raise HTTPException(409, "서버 설정 변경 허용을 먼저 선택하세요")
    if not body.enabled:
        for r in objects("run"):
            j = r["snapshot"]
            if r["status"] in ACTIVE and j["source_id"] == ident and str(j["options"].get("mode", "")).upper() in {"LIVE", "LIVEONLY"}:
                raise HTTPException(409, "실행 중인 LIVE 소스 알림을 끌 수 없습니다")
    p = secret_profile(ident)
    results = []
    for name, c in await node_clients(p):
        try:
            current = (await c.config_get("notify-keyspace-events")).get("notify-keyspace-events", "")
            if name not in body.expected or body.expected[name] is None or set(current) != set(body.expected[name]):
                raise HTTPException(409, "알림 설정 또는 topology가 변경됐습니다. 다시 탐지한 뒤 적용하세요")
            # Preserve all existing classes. RIOTX's own preflight requires KEA coverage.
            desired = "".join(dict.fromkeys(current + "KEA")) if body.enabled else ""
            await c.config_set("notify-keyspace-events", desired)
            verified = (await c.config_get("notify-keyspace-events")).get("notify-keyspace-events", "")
            results.append({"node": name, "before": current, "after": verified, "ok": notification_status(verified) == ("enabled" if body.enabled else "disabled")})
        except HTTPException:
            raise
        except Exception as exc:
            results.append({"node": name, "ok": False, "error": safe_error(exc)})
        finally:
            await c.aclose()
    put("audit", {"id": uid(), "time": now(), "profile_id": ident, "action": "notify-keyspace-events", "results": results})
    await probe(p)
    return {"results": results, "complete": all(r["ok"] for r in results), "telemetry": telemetry[ident], "persistent": False}


class DeletionRequest(BaseModel):
    scope: str
    job_id: str = ""
    workspace: str = ""
    expected_ids: list[str] | None = None


def deletion_preview(body):
    if body.scope not in {"job", "workspace"}:
        raise HTTPException(422, "삭제 대상을 확인하세요")
    if body.scope == "job":
        get("job", body.job_id)
    elif not body.workspace:
        raise HTTPException(422, "작업공간을 선택하세요")
    jobs = [resolve_job(j) for j in objects("job")]
    targets = deletion_targets(jobs, job_id=body.job_id if body.scope == "job" else "",
                               workspace=body.workspace if body.scope == "workspace" else None)
    if not targets:
        raise HTTPException(404, "삭제할 항목이 없습니다")
    active = active_deletion_runs(targets, objects("run"), ACTIVE)
    return {"jobs": [{k: j[k] for k in ("id", "name", "kind", "workspace")} for j in targets],
            "blocked": bool(active), "active_runs": [r["id"] for r in active],
            "label": body.workspace if body.scope == "workspace" else next(j["name"] for j in targets if j["id"] == body.job_id)}


@app.post("/api/deletions/preview")
async def preview_deletion(body: DeletionRequest):
    return deletion_preview(body)


@app.post("/api/deletions")
async def delete_entries(body: DeletionRequest):
    preview = deletion_preview(body)
    ids = {j["id"] for j in preview["jobs"]}
    if body.expected_ids is None or set(body.expected_ids) != ids:
        raise HTTPException(409, "삭제 대상이 변경됐습니다. 옵션 메뉴에서 다시 확인하세요")
    if preview["blocked"]:
        raise HTTPException(409, "실행 중이거나 대기 중인 작업이 있습니다. 실행을 종료한 뒤 삭제하세요")
    # No await between active-run checks and the transaction: submissions cannot
    # slip into this deletion. Jobs, logs, profiles and Redis data are retained.
    batch = {"id": uid(), "label": preview["label"], "scope": body.scope,
             "created_at": now(), "jobs": preview["jobs"]}
    with db:
        for ident in ids:
            job = get("job", ident)
            job.update(deleted_at=batch["created_at"], deletion_id=batch["id"])
            db.execute("UPDATE objects SET body=? WHERE kind='job' AND id=?", (json.dumps(job, ensure_ascii=False), ident))
        db.execute("INSERT INTO objects VALUES ('deletion',?,?)", (batch["id"], json.dumps(batch, ensure_ascii=False)))
    return {"deleted_ids": sorted(ids), "deletion": batch}


@app.post("/api/deletions/{ident}/restore")
async def restore_entries(ident: str):
    batch = get("deletion", ident)
    if batch.get("restored_at"):
        raise HTTPException(409, "이미 복원한 항목입니다")
    jobs = [get("job", j["id"], include_deleted=True) for j in batch["jobs"]]
    if any(j.get("deletion_id") != ident or not j.get("deleted_at") for j in jobs):
        raise HTTPException(409, "삭제 상태가 변경됐습니다. 목록을 새로고침하세요")
    available = {j["id"]: j for j in [*objects("job"), *jobs]}
    for job in jobs:
        if job.get("parent_job_id"):
            parent = available.get(job["parent_job_id"])
            if not parent or parent["kind"] != "replicate":
                raise HTTPException(409, "상위 복제 작업을 먼저 복원하세요")
    with db:
        for job in jobs:
            job.pop("deleted_at", None)
            job.pop("deletion_id", None)
            db.execute("UPDATE objects SET body=? WHERE kind='job' AND id=?", (json.dumps(job, ensure_ascii=False), job["id"]))
        batch["restored_at"] = now()
        db.execute("UPDATE objects SET body=? WHERE kind='deletion' AND id=?", (json.dumps(batch, ensure_ascii=False), ident))
    return {"restored_ids": [j["id"] for j in jobs]}


@app.post("/api/jobs")
async def create_job(body: Job, version: str = ''):
    j = body.model_dump() | {"id":uid()}
    parent = comparison_parent(j, objects("job"))
    if parent:
        j["parent_job_id"] = parent["id"]
    resolved = resolve_job(j)
    if resolved.get("inheritance_error"):
        raise HTTPException(422, resolved["inheritance_error"])
    build_command(resolved, "validate")
    await check_json_source(j, version)
    return put("job", j | {"revision": 1, "created_at": now()})


@app.put("/api/jobs/{ident}")
async def edit_job(ident: str, body: Job, version: str = ''):
    old = get("job", ident)
    bind_comparisons()
    j = body.model_dump() | {'id':ident}
    if old['kind'] in adapters.CDC and any(r['job_id']==ident for r in objects('run')) and adapters.cdc_identity(old)!=adapters.cdc_identity(j):
        raise HTTPException(409,'Checkpoint identity changed; create a new CDC job')
    if old.get("parent_job_id"):
        j["parent_job_id"] = old["parent_job_id"]
    resolved = resolve_job(j)
    if resolved.get("inheritance_error"):
        raise HTTPException(422, resolved["inheritance_error"])
    build_command(resolved, "validate")
    await check_json_source(j, version)
    if get('job',ident).get('revision') != old.get('revision'):
        raise HTTPException(409,'작업 또는 입력 파일이 변경됐습니다. 다시 실행하세요')
    return put("job", j | {"id": ident, "revision": old["revision"] + 1, "created_at": old["created_at"]})


@app.post("/api/jobs/{ident}/validate")
async def validate_job(ident: str):
    j = resolve_job(get("job", ident))
    await preflight(j)
    await check_json_source(j)
    args, _ = build_command(j, "preview")
    return {"valid": True, "command": redact(" ".join(args)), "note": "도움말·설정 검증입니다. SQL·SpEL 및 실제 전송 결과는 실행 시 검증됩니다"}


@app.post("/api/jobs/{ident}/runs")
async def start(ident: str):
    return await queue_run(ident)


async def queue_run(ident: str, automatic: bool = False):
    j = resolve_job(get("job", ident))
    if sum(r["status"] in ACTIVE for r in objects("run")) >= 50:
        raise HTTPException(429, "대기열 한도 50개에 도달했습니다")
    await preflight(j)
    # Preflight does Redis I/O. Recheck visibility/settings after that await so
    # deleting a job or its parent cannot leave a newly queued orphan run.
    if resolve_job(get("job", ident)) != j:
        raise HTTPException(409, "작업 설정이 변경됐습니다. 새로고침 후 다시 실행하세요")
    if uses_file(j):
        source = await refresh_file(j, force=True)
        if not source.get("snapshot_file") or source.get("error"):
            raise HTTPException(409, source.get("error") or "입력 파일 확인 중입니다")
        if resolve_job(get("job", ident)) != j:
            raise HTTPException(409, "파일 확인 중 작업 설정이 변경됐습니다")
        # No await between the final conflict check and queue insertion.
        await preflight(j)
        if resolve_job(get("job", ident)) != j or metadata(input_path(get("file",j["file_id"])),file_limit(get("file",j["file_id"]))) != source["metadata"]:
            raise HTTPException(409, "작업 또는 입력 파일이 변경됐습니다. 다시 실행하세요")
        if automatic and (get_watch(j).get('attempted')==source['fingerprint'] or any(
            r['job_id']==ident and r['status'] in ACTIVE for r in objects('run'))):
            raise HTTPException(409,'Import already submitted.')
        if automatic and not j.get("watch_file", True):
            raise HTTPException(409, "자동 가져오기가 비활성화되었습니다")
        j = j | {"file_source": source}
    if j.get('source_mode') or j['kind'] in adapters.CDC or j['kind'] in {'mongo-import','compare'}:
        j = j | {'_endpoint_signature':endpoint_signature(j)}
    if is_managed(j) or j.get('source_mode')=='rdb':
        j=j|{'_ingest_settings':ingest_settings(j)}
    run = {"id": uid(), "job_id": ident, "snapshot": j | {"_execution":{"engine":adapters.engine(j),"command":adapters.cli(j),"runtime_version":RUNTIME["version"],"options":adapters.normalize_options(j)}}, "status": "QUEUED", "created_at": now(), "validation": "NOT_RUN", "trigger": "file-change" if automatic else "manual"}
    if uses_file(j):
        watch = get_watch(j)
        put("file-watch", watch | {"attempted": source["fingerprint"], "armed": True, "last_run_id": run["id"], "error": None})
    put("run", run)
    run_tasks[run["id"]] = asyncio.create_task(execute_run(run))
    return run


@app.post("/api/runs/{ident}/cancel")
async def cancel(ident: str):
    r = get("run", ident)
    if r["status"] not in ACTIVE:
        raise HTTPException(409, "실행 중인 잡이 아닙니다")
    if ident not in processes:
        task = run_tasks.get(ident)
        if task:
            task.cancel()
        return put("run", r | {"status": "CANCELLED", "ended_at": now()})
    put("run", r | {"status": "CANCELLING"})
    proc = processes[ident][0]
    os.killpg(proc.pid, signal.SIGTERM)
    async def force():
        await asyncio.sleep(8)
        if proc.returncode is None:
            os.killpg(proc.pid, signal.SIGKILL)
    asyncio.create_task(force())
    return {"status": "CANCELLING"}


@app.get("/api/runs/{ident}/progress")
async def run_progress(ident: str):
    run=public_run(get('run',ident))
    return {'comparison_result':run.get('comparison_result'),'status':run['status'],'execution':run['snapshot'].get('_execution'),**run.get('progress',adapters.progress_initial(run['snapshot']))}


@app.get("/api/runs/{ident}/connector-state")
async def connector_state(ident: str):
    run=get('run',ident);job=run['snapshot']
    if job['kind'] not in adapters.CDC:raise HTTPException(422,'This run is not a CDC job')
    scope='wb:cdc:'+job['id']+':'
    verify_run_endpoints(job)
    c=binary_client(secret_profile(job['target_id']));items=[]
    try:
        for key in [scope+'offsets']:
            typ=await c.type(key);typ=typ.decode() if isinstance(typ,bytes) else typ
            items.append({'key':key,'type':typ,'exists':typ!='none','entries':await c.hlen(key) if typ=='hash' else None})
        async for key in c.scan_iter(match=scope+'checkpoint:*',count=20):
            if len(items)>=100:break
            items.append({'key_hash':hashlib.sha256(key).hexdigest()[:12],'exists':True})
    finally:await c.aclose()
    return {'scope':scope,'streams_prefix':scope+'data:','tables':job['connector']['tables'],'checkpoint_metadata':items,'truncated':len(items)>=100,'observed_at':now(),'validation':'generated-only' if job['connector'].get('generated') else 'not-verified','source':'redis-read','note':'Checkpoint payloads and source row identifiers are not exposed'}


@app.get("/api/runs/{ident}/logs")
async def logs(ident: str):
    get("run", ident)
    return [json.loads(r["body"]) | {"seq": r["seq"]} for r in db.execute("SELECT seq,body FROM logs WHERE run=? ORDER BY seq", (ident,))]


@app.get("/api/runs/{ident}/events")
async def events(ident: str, request: Request):
    get("run", ident)
    async def stream():
        header = request.headers.get("last-event-id", "0")
        seq = int(header) if header.isdigit() else 0
        while not await request.is_disconnected():
            rows = db.execute("SELECT seq,body FROM logs WHERE run=? AND seq>? ORDER BY seq LIMIT 100", (ident, seq)).fetchall()
            for row in rows:
                seq = row["seq"]
                yield f"id: {seq}\nevent: log\ndata: {row['body']}\n\n"
            yield f"event: state\ndata: {json.dumps(public_run(get('run', ident)))}\n\n"
            await asyncio.sleep(2)
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


async def save_upload(file, ident, old=None):
    size = 0
    path = DATA / "files" / ident
    temporary = path.with_name(uid() + ".upload")
    try:
        with temporary.open("wb") as f:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > 100 * 1024 * 1024:
                    raise HTTPException(413, "파일 한도는 100MB입니다")
                f.write(chunk)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return put("file", {"id": ident, "name": Path(file.filename or "upload").name, "size": size,
        "created_at": old["created_at"] if old else now(), "updated_at": now()})


@app.post("/api/files")
async def upload(file: UploadFile):
    return await save_upload(file, uid())


@app.put("/api/files/{ident}")
async def replace_file(ident: str, file: UploadFile):
    old = get("file", ident)
    if old.get("library"): raise HTTPException(409,"Replace the file on the import volume.")
    return await save_upload(file, ident, old)


@app.get("/api/runs/{ident}/artifact")
async def artifact(ident: str):
    r = get("run", ident)
    if not r.get("artifact"):
        raise HTTPException(404, "결과 파일이 없습니다")
    return FileResponse(DATA / "files" / r["artifact"], filename=r["artifact"], media_type="application/json")


@app.post("/api/demo/activity")
async def demo_activity():
    if os.getenv("DEMO_ENABLED") != "true":
        raise HTTPException(404)
    # Fixed env-owned endpoint and prefix: never follows an arbitrary user profile.
    c = redis.Redis.from_url(os.environ["DEMO_SOURCE"], decode_responses=True)
    try:
        for i in range(30):
            await c.hset(f"workbench:demo:customer:{i}", mapping={"id": i, "updated": now(), "amount": i * 100})
        await c.set("workbench:demo:session", "demo", ex=10)
    finally:
        await c.aclose()
    return {"written": 31, "prefix": "workbench:demo:", "time": now()}


STATIC = ROOT / "static"
if STATIC.exists():
    app.mount("/", StaticFiles(directory=STATIC, html=True), name="ui")
