"""Run with python -m tests.evals.outline_lab. Only disposable Docker resources."""

import asyncio
import base64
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
from unittest.mock import patch
from uuid import UUID

import asyncpg
import httpx
from alembic import command
from alembic.config import Config

from niles.actions.outline import Outline
from niles.crypto import FieldEncryptor
from niles.outline_store import OutlineStore
from tests.evals.outline_cases import CORPUS, compare, simple_answers
from tests.evals.outline_acceptance import DOCUMENTS, acceptance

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
def lab(*, corpus=None, private_marker="Bernstein"):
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
            }).then(async r=>console.log(JSON.stringify([r.status,Buffer.from(await r.arrayBuffer()).toString("base64"),
                Object.fromEntries([...r.headers].filter(([k])=>["location","content-type","retry-after"].includes(k)))]))).catch(()=>console.log('[503,"",{}]'));
            """
            status, content, headers = json.loads(docker("exec", "-i", api, "node", "-e", script, data=payload))
            if "location" in headers:
                headers["location"] = headers["location"].replace(
                    "http://localhost:3000/", "https://wiki.example.invalid/", 1
                )
            return httpx.Response(status, stream=httpx.ByteStream(base64.b64decode(content)), headers=headers)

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
            "exec",
            "-i",
            "-e",
            "LAB_CORPUS",
            "-e",
            "LAB_PRIVATE_MARKER",
            "-e",
            "LAB_COMPARE",
            "-e",
            "LAB_PREVIEW",
            api,
            "node",
            "-",
            data=source,
            env={
                "LAB_PRIVATE_MARKER": private_marker,
                "LAB_PREVIEW": str(int("--preview" in sys.argv)),
                "LAB_CORPUS": json.dumps(
                    corpus if corpus is not None else DOCUMENTS if "--acceptance" in sys.argv else CORPUS
                ),
                "LAB_COMPARE": str(int("--compare" in sys.argv)),
            },
        )
        yield transport, json.loads(result.split("LAB_RESULT:")[-1]), db


@contextmanager
def index_db():
    password = secrets.token_hex(24)
    cid = docker(
        "run",
        "-d",
        "--tmpfs",
        "/var/lib/postgresql/data",
        "-p",
        "127.0.0.1::5432",
        "-e",
        "POSTGRES_PASSWORD",
        PG,
        env={"POSTGRES_PASSWORD": password},
    )
    try:
        host, port = docker("port", cid, "5432/tcp").split(":")
        assert host == "127.0.0.1" and int(port) > 1024
        for _ in range(30):
            try:
                docker("exec", cid, "pg_isready", "-h", host, "-U", "postgres")
                break
            except subprocess.CalledProcessError:
                time.sleep(1)
        else:
            raise RuntimeError("Temporärer Index nicht bereit")
        check_migration(cid)
        yield dict(
            host=host, port=int(port), database="postgres", user="postgres", password=password, min_size=1, max_size=3
        )
    finally:
        docker("rm", "-fv", cid)


async def smoke(transport, fixture, db, options, *, formats=None):
    origin = "https://wiki.example.invalid"
    settings = SimpleNamespace(
        llm_model="qwen3:8b",
        llm_timeout=120,
        llm_num_ctx=4096,
        timezone="Europe/Vienna",
        outline_free_text_answers=False,
    )
    async with (
        asyncpg.create_pool(**options) as pool,
        httpx.AsyncClient(base_url=origin, transport=transport) as wiki,
        httpx.AsyncClient(base_url="http://127.0.0.1:11434", trust_env=False, timeout=120) as model,
    ):
        store = OutlineStore(pool, FieldEncryptor(FieldEncryptor.generate_key()), origin)
        action = Outline(store, wiki, model, settings, files=transport)
        await action.connect(1, fixture["keys"][0])
        await action.connect(2, fixture["keys"][1])
        assert set(await store.owners()) == {1, 2}
        await action.sync()
        assert not await store.owners()
        one, two = await store.get(1), await store.get(2)
        assert one.indexed_at and two.indexed_at
        assert await store.status(1) == (one.indexed_at, len(fixture["ids"]) + 1)
        if fixture["image"]:
            document = UUID(fixture["private"])
            image = UUID(fixture["image"])
            files = await action.preview(1, document, None)
            assert [f.id for f in files] == [image]
            mime, data = await action.preview(1, document, image)
            assert mime == "image/png" and data.startswith(b"\x89PNG")
            print("Lokale Outline-Bildvorschau bestanden.")
        assert await store.fingerprints(one, UUID(fixture["private"]))
        assert not await store.fingerprints(two, UUID(fixture["private"]))
        with patch.object(model, "post", side_effect=AssertionError("Unveränderte Abschnitte erneut eingebettet")):
            await action.sync_connection(one)
        print("Persönliche Indexierung und unveränderter Zweitlauf bestanden.")
        question = "Welchen Prüfmarker hat Orion?"
        first = await action._document(fixture["keys"][0], UUID(fixture["private"]))
        assert "Bernstein" in first.text
        text, sources = await action.search_outline(1, question)
        if not sources:
            raise RuntimeError(text)
        assert "Bernstein" in text and sources[0]["url"] == store.origin + first.url
        print("Lokaler Qwen-Dialog mit verifiziertem Originalbeleg bestanden.")
        result = await anext(action.stream_outline(1, "Was hat sich seit letzter Woche bei Orion geändert?"))
        assert len(result.hits) == 1 and result.hits[0]["url"] == store.origin + first.url, result.text
        print("Paginierte Änderungsliste bestanden.")
        await action.connect(1, fixture["keys"][0])
        await store.invalidate(1, one)
        assert not await store.fingerprints(one, UUID(fixture["private"]))
        assert await store.owners() == [1]
        await action.sync()
        one = await store.get(1)
        assert await store.fingerprints(one, UUID(fixture["private"]))
        with patch.object(model, "post", wraps=model.post) as post:
            result = await anext(action.stream_outline(1, "Finde Orion"))
            assert any(hit["url"] == origin + first.url for hit in result.hits)
            assert post.await_count == 1 and post.await_args.args[0] == "/api/embed"
        print("Schlüsselwechsel, Neuaufbau und Suche ohne Dialogmodell bestanden.")
        await store.remove(1)
        assert not await store.fingerprints(one, UUID(fixture["private"]))
        assert await store.fingerprints(two, UUID(fixture["ids"][0]))
        print("Trennung ohne Auswirkung auf das zweite Konto bestanden.")
        if "--acceptance" in sys.argv:
            await acceptance(action, two, fixture["ids"])
        if "--vector3" in sys.argv:
            docs = [await action._document(two.key, UUID(doc_id)) for doc_id in fixture["ids"]]
            await simple_answers(action, docs)
        if "--compare" in sys.argv or formats:

            def sql(rows):
                before = """CREATE EXTENSION IF NOT EXISTS vector;
                    CREATE TEMP TABLE lab (id int, document boolean, embedding vector(768), terms text);
                    COPY lab FROM STDIN;"""
                after = """SELECT json_build_array(
                        COALESCE((array_agg(d.id ORDER BY score DESC, d.id) FILTER (WHERE score IS NOT NULL))[1:5], '{}'),
                        COALESCE((array_agg(d.id ORDER BY score + bonus DESC, d.id) FILTER (WHERE score IS NOT NULL))[1:3], '{}'))
                    FROM lab q LEFT JOIN LATERAL (
                        SELECT id, 1 - (embedding <=> q.embedding) AS score,
                            CASE WHEN string_to_array(terms, ' ') && string_to_array(q.terms, ' ')
                                THEN 0.10 ELSE 0 END AS bonus
                        FROM lab WHERE document AND 1 - (embedding <=> q.embedding) > 0.30
                    ) d ON true WHERE NOT q.document GROUP BY q.id ORDER BY q.id;"""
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

            simple = "--simple" in sys.argv
            prompts = "--prompts" in sys.argv
            await compare(
                action, fixture, sql, answers="--answers" in sys.argv, simple=simple, prompts=prompts, formats=formats
            )
            if simple or prompts or formats:
                return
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
    command.upgrade(config, "017:019", sql=True)
    command.downgrade(config, "019:017", sql=True)
    command.upgrade(config, "017:019", sql=True)
    sql = """CREATE EXTENSION vector;
        CREATE TABLE users (id serial PRIMARY KEY, is_active boolean default true);
        INSERT INTO users(id) VALUES (1),(2);
        CREATE TABLE alembic_version(version_num varchar(32) PRIMARY KEY);
        INSERT INTO alembic_version VALUES ('017');\n"""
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
    print("Alembic 017 → 019 → 017 → 019 im Labor bestanden.")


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
        with index_db() as options:
            asyncio.run(smoke(transport, fixture, db, options))
