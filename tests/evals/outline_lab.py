"""Run with python -m tests.evals.outline_lab. Only disposable Docker resources."""

import asyncio
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from io import StringIO
from contextlib import ExitStack, contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
from alembic import command
from alembic.config import Config

from niles.actions.outline import Outline
from tests.evals.outline_cases import CORPUS, compare

IMAGE = (
    "docker.getoutline.com/outlinewiki/outline@sha256:72281a2664d5128729f28c649595a3f32e3910db272b5c97da3389e759958c87"
)
PG = "pgvector/pgvector@sha256:88164492558c9773a1e17a8305abaca7863e05b3d8bbcdb792774890a2047e06"
REDIS = "redis@sha256:6ab0b6e7381779332f97b8ca76193e45b0756f38d4c0dcda72dbb3c32061ab99"


def docker(*args, data=None, env=None):
    executable = shutil.which("docker")
    if not executable:
        raise RuntimeError("Docker fehlt")
    return subprocess.run(  # noqa: S603
        [executable, *args],
        input=data,
        text=True,
        check=True,
        stdout=subprocess.PIPE,
        env={**os.environ, **(env or {})},
        timeout=120,
    ).stdout.strip()


@contextmanager
def lab():
    network = "niles-outline-lab-" + secrets.token_hex(6)
    password = secrets.token_hex(24)
    with ExitStack() as stack:
        docker("network", "create", "--internal", network)
        stack.callback(docker, "network", "rm", network)

        def start(name, image, env, *options):
            flags = [flag for k in env for flag in ("-e", k)]
            cid = docker("run", "-d", "--network", network, "--network-alias", name, *flags, *options, image, env=env)
            stack.callback(docker, "rm", "-fv", cid)
            return cid

        db = start("db", PG, {"POSTGRES_PASSWORD": password, "POSTGRES_DB": "outline"})
        start("cache", REDIS, {})
        for _ in range(30):
            try:
                docker("exec", db, "pg_isready", "-h", "127.0.0.1", "-U", "postgres")
                break
            except subprocess.CalledProcessError:
                time.sleep(1)
        else:
            raise RuntimeError("Labor-Datenbank nicht bereit")
        api = start(
            "wiki",
            IMAGE,
            {
                "URL": "http://localhost:3000",
                "FORCE_HTTPS": "false",
                "DATABASE_URL": f"postgres://postgres:{password}@db:5432/outline",
                "PGSSLMODE": "disable",
                "REDIS_URL": "redis://cache:6379",
                "SECRET_KEY": secrets.token_hex(32),
                "UTILS_SECRET": secrets.token_hex(32),
                "FILE_STORAGE": "local",
                "ENABLE_UPDATES": "false",
            },
        )
        base = "http://127.0.0.1:3000"

        def send(request):
            if request.url.path == "/api/documents.search":
                time.sleep(0.65)  # Outline 1.14.1: at most 100 searches per minute.
            payload = json.dumps([request.url.raw_path.decode(), dict(request.headers), request.content.decode()])
            script = """
            const [path, headers, body] = JSON.parse(require("fs").readFileSync(0, "utf8"));
            delete headers.host;
            fetch("http://127.0.0.1:3000"+path, {
                method:body?"POST":"GET", headers, body:body||undefined,
                redirect:"manual"
            }).then(async r=>console.log(JSON.stringify([r.status,await r.text(),r.headers.get("retry-after")]))).catch(()=>console.log('[503,"",null]'));
            """
            status, content, retry = json.loads(docker("exec", "-i", api, "node", "-e", script, data=payload))
            return httpx.Response(status, content=content, headers={"retry-after": retry} if retry else {})

        transport = httpx.MockTransport(send)
        for _ in range(90):
            if docker("inspect", "-f", "{{.State.Running}}", api) != "true":
                raise RuntimeError("Outline-Start fehlgeschlagen")
            if send(httpx.Request("GET", base + "/_health")).is_success:
                break
            time.sleep(1)
        else:
            raise RuntimeError("Outline-Labor nicht bereit")
        source = Path(__file__).with_name("outline_seed.cjs").read_text()
        result = docker(
            "exec", "-i", "-e", "LAB_CORPUS", api, "node", "-", data=source, env={"LAB_CORPUS": json.dumps(CORPUS)}
        )
        yield transport, json.loads(result.split("LAB_RESULT:")[-1]), db


async def smoke(transport, fixture, db):
    store = AsyncMock()
    store.origin = "https://wiki.example.invalid"
    settings = SimpleNamespace(llm_timeout=120, llm_num_ctx=4096, timezone="Europe/Vienna")
    async with (
        httpx.AsyncClient(base_url=store.origin, transport=transport) as wiki,
        httpx.AsyncClient(base_url="http://127.0.0.1:11434", trust_env=False, timeout=120) as model,
    ):
        action = Outline(store, wiki, model, settings)
        await action.connect(1, fixture["keys"][0])
        store.get.return_value = store.save.await_args.args[1]
        question = "Welchen Prüfmarker hat Orion?"
        first = await action._document(fixture["keys"][0], UUID(fixture["private"]))
        assert "Bernstein" in first.text
        text, sources = await action.search_outline(1, question)
        if not sources:
            raise RuntimeError(text)
        assert "Bernstein" in text and sources[0]["url"] == store.origin + first.url
        print("Lokaler Qwen-Dialog mit verifiziertem Originalbeleg bestanden.")
        text, sources = await action.search_outline(1, "Was hat sich seit letzter Woche bei Orion geändert?")
        if not sources:
            raise RuntimeError(text)
        assert len(sources) == 1 and sources[0]["url"] == store.origin + first.url
        print("Paginierte Änderungsliste bestanden.")
        if "--compare" in sys.argv:

            def sql(rows):
                before = """CREATE EXTENSION IF NOT EXISTS vector;
                    CREATE TEMP TABLE lab (id int, document boolean, embedding vector(768));
                    COPY lab FROM STDIN;"""
                after = """SELECT array_to_json(ARRAY(SELECT d.id FROM lab d WHERE d.document
                            ORDER BY d.embedding <=> q.embedding, d.id LIMIT 5))
                    FROM lab q WHERE NOT q.document ORDER BY q.id;"""
                return docker(
                    "exec",
                    "-i",
                    db,
                    "psql",
                    "-qAtX",
                    "-U",
                    "postgres",
                    "-d",
                    "postgres",
                    "-v",
                    "ON_ERROR_STOP=1",
                    data="\n".join([before, rows, r"\.", after]),
                )

            await compare(action, fixture, sql)
            timing = docker(
                "exec",
                "-i",
                db,
                "psql",
                "-qAtX",
                "-U",
                "postgres",
                "-d",
                "postgres",
                "-v",
                "ON_ERROR_STOP=1",
                data="""SELECT setseed(0.3);
                CREATE TEMP TABLE load AS SELECT i, ARRAY(SELECT random() FROM generate_series(1,768) WHERE i>0)::vector(768) AS v FROM generate_series(1,10000) i;
                CREATE TEMP TABLE samples (elapsed double precision);
                DO $$ DECLARE start_time timestamptz; needle vector(768);
                BEGIN FOR k IN 1..100 LOOP
                    SELECT v INTO needle FROM load WHERE i=k;
                    start_time := clock_timestamp();
                    PERFORM i FROM load ORDER BY v <=> needle LIMIT 5;
                    INSERT INTO samples VALUES (1000 * extract(epoch FROM clock_timestamp()-start_time));
                END LOOP; END $$;
                SELECT percentile_disc(0.95) WITHIN GROUP (ORDER BY elapsed) FROM samples;""",
            )
            print(f"pgvector 10.000 × 768, 100 lokale Abfragen, p95: {float(timing):.2f} ms")


def check_migration(db):
    buffer = StringIO()
    config = Config("alembic.ini", output_buffer=buffer)
    config.set_main_option("sqlalchemy.url", "postgresql://localhost/postgres")
    command.upgrade(config, "017:018", sql=True)
    command.downgrade(config, "018:017", sql=True)
    sql = "CREATE TABLE users (id serial PRIMARY KEY); CREATE TABLE alembic_version(version_num varchar(32) PRIMARY KEY); INSERT INTO alembic_version VALUES ('017');\n"
    docker(
        "exec",
        "-i",
        db,
        "psql",
        "-qAtX",
        "-U",
        "postgres",
        "-d",
        "postgres",
        "-v",
        "ON_ERROR_STOP=1",
        data=sql + buffer.getvalue(),
    )
    print("Alembic 017 → 018 → 017 im Labor bestanden.")


if __name__ == "__main__":
    with lab() as (transport, fixture, db):
        for index, key in enumerate(fixture["keys"]):
            with httpx.Client(
                transport=transport,
                base_url="http://localhost:3000",
                headers={"Authorization": "Bearer " + key},
                trust_env=False,
            ) as client:
                user = client.post("/api/auth.info", json={}).raise_for_status().json()["data"]["user"]
                assert user["id"] == fixture["users"][index]
                result = client.post("/api/documents.info", json={"id": fixture["private"]})
                assert result.status_code in ({200} if index == 0 else {403, 404})
        print("Outline 1.14.1: Identität und privater Dokumentzugriff für zwei Konten geprüft.")
        check_migration(db)
        asyncio.run(smoke(transport, fixture, db))
