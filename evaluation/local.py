"""Local developer workflow. Keep evidence validation in run.py."""

import hashlib
import http.client
import importlib.metadata
import json
import os
import platform
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = Path.home() / ".niles-eval"
PY = [sys.executable, "-B"]
RUNNER = [*PY, str(ROOT / "evaluation/run.py")]
OUTLINE_MODES = ("outline", "outline-prompts", "outline-holdout", "outline-models", "outline-gemma", "p7")
GEMMA_12B = "gemma4:12b-it-qat"
TOOL_MODELS = ("qwen3:8b", GEMMA_12B)
E4B = "gemma4:e4b-it-qat"
HELP = """make eval            Gesamtprüfung inkl. 312 Dialogdurchläufen und Outline-Abnahme
make eval-quick      Synthetische Tests ohne Modell
make eval-report     Letzten erfassten Lauf prüfen
make eval-compare    Mit dem vorigen Lauf desselben Modus vergleichen
make eval-validate   Framework ohne Produktlauf prüfen
make eval-help       Diese Übersicht

Einzelprüfung: make eval FIELD=memory
  Ohne Modell: architecture appsec privacy memory autonomy reliability lab
  Mit Modell:  check grounding factuality moderation safety security benchmark lab-model 12
  Outline:     outline (JSON und P4, Docker und lokales Ollama, 243 Fälle)
               outline-prompts (P6: drei Prompts mit identischen lokalen P5-Auszügen)
               outline-holdout (P6.4: P4, Beispiele und adaptive Auswahl, 192 Aufrufe)
               outline-models (P6.5: Qwen-Paar oder OUTLINE_PAIR=granite-gemma, Vorprüfungen + 256 Aufrufe)
               outline-gemma (P6.6: Gemma Few-Shot, Docker und Ollama, 143 Fälle)
               p7-check (externer Datensatz, offline), p7 (150 Fragen, Docker und lokales Ollama)
  Werkzeuge:   tool-models (P6.7: Qwen3 vs. Gemma, isoliertes Ollama, simulierte Dienste)
  P6.8:        GEMMA=e4b bei outline-gemma oder tool-models für Gemma E4B allein
  P6.9:        FIELD=tool-models GEMMA=12b-blocks (Web an, dann aus, mit Ollama-Zeiten)
  P6.10:       FIELD=tool-models GEMMA=12b-clock (Uhrzeit nach den Werkzeugen)
  P6.13a:      FIELD=diagnostics (Wetterpaar und sechs Outline-Fälle, keine Abnahme)
  Auswertung:  open trace pairs probes

Produktläufe: macOS, uv sync --frozen --extra dev, Ollama mit gemma4:12b-it-qat.
Details und manuelle Parameter siehe evaluation/README.md."""
PROFILE = r"""(version 1)
(allow default)
(deny network-outbound)
(allow network-outbound (remote tcp "localhost:PORT"))
(deny file-read-data (regex #"/\.env(\..*)?$"))
(deny file-write* (subpath (param "REPO")))"""
# tiktoken/load.py cache filename and tiktoken_ext/openai_public.py expected SHA-256.
ENCODING_FILE = "9b5ad71b2ce5302211f9c61530b329a4922fc6a4"
ENCODING_HASH = "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7"
ENCODING_PROBE = "import tiktoken; tiktoken.get_encoding('cl100k_base').encode('Niles')"
# Ollama starts local runners on dynamically selected ports.
SERVER_PROFILE = (
    PROFILE.replace("PORT", "*")
    + """
(deny network-outbound (remote tcp "localhost:11434"))
(deny network-outbound (remote tcp "localhost:5432"))
"""
)
PROBE = """
import socket, sys
if len(sys.argv)>1:
    with socket.create_connection(("127.0.0.1", int(sys.argv[1])), 3):
        pass
for blocked in (11434,5432):
    try:
        socket.create_connection(("127.0.0.1",blocked),3).close()
    except PermissionError:
        continue
    sys.exit(f"Sandbox lässt Port {blocked} zu")
"""
MIN_FREE = 2 * 1024**3


def ensure(ok, message):
    if not ok:
        raise ValueError(message)


def command(args, **kwargs):
    return subprocess.run(args, cwd=ROOT, text=True, **kwargs)  # noqa: S603


def git(*args):
    return command([shutil.which("git") or "/usr/bin/git", *args], stdout=subprocess.PIPE, check=True).stdout.strip()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, sort_keys=True, indent=2)
    return sha(path)


def context(folder, model, ollama, database=None):
    import run

    def files(*paths):
        return {p: sha(ROOT / p) for p in paths}

    runtime = dict(
        python=sha(Path(sys.executable)),
        version=sys.version,
        os=platform.platform(),
        ollama=sha(Path(ollama)),
        packages=sorted((d.name, d.version) for d in importlib.metadata.distributions() if d.name),
    )
    config = dict(
        files=files(
            "src/niles/config.py",
            "tests/evals/agent.py",
            "tests/evals/s6_local.py",
            "tests/evals/field01.py",
            "tests/evals/field03.py",
            "tests/evals/field06.py",
            "src/niles/actions/notion.py",
            "src/niles/agent/citations.py",
        ),
        context_length=model["context_length"],
        sandbox=PROFILE,
        server_sandbox=SERVER_PROFILE,
        cloud=False,
        cl100k_base=ENCODING_HASH,
    )
    if database:
        config["database"] = database
    tools = files(*git("ls-files", "src/niles/agent/tool_defs.py", "src/niles/agent/tools").splitlines())
    ensure(tools, "Tooldefinitionen fehlen")
    data = files("tests/evals/s6_cases.json", "evaluation/catalog.yaml")
    values = {
        k: save(folder / (k + ".json"), v)
        for k, v in dict(image=runtime, config=config, tools=tools, data=data).items()
    }
    values.update(
        model=model["name"],
        model_digest=model["digest"],
        models=run.model_set({"dialog": model["name"]}, [model]),
        quantization=model["details"]["quantization_level"],
        prompt=sha(ROOT / "config/soul.md"),
    )
    path = folder / "context.json"
    save(path, values)
    return path


def api(port, route, payload=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=180 if payload else 5)
    try:
        conn.request(
            "POST" if payload else "GET",
            "/api/" + route,
            json.dumps(payload) if payload else None,
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        ensure(response.status == 200, f"Ollama {route} HTTP {response.status}. Modell lokal installiert?")
        return json.load(response)
    finally:
        conn.close()


def tokenizer_cache(home):
    # The previous env -i workflow used the system temp directory on macOS.
    roots = [Path(os.environ[key]) for key in ("TIKTOKEN_CACHE_DIR", "DATA_GYM_CACHE_DIR") if os.getenv(key)]
    roots.append(Path(tempfile.gettempdir()) / "data-gym-cache")
    roots.append(Path("/tmp/data-gym-cache"))  # noqa: S108 - read only, pinned digest
    for root in roots:
        try:
            fd = os.open(root / ENCODING_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size > 4_000_000:
                    continue
                data = stream.read(4_000_001)
        except OSError:
            continue
        if hashlib.sha256(data).hexdigest() == ENCODING_HASH:
            dest = home / "tiktoken"
            dest.mkdir(mode=0o700)
            (dest / ENCODING_FILE).write_bytes(data)
            return str(dest)
    raise ValueError("cl100k_base fehlt oder Prüfsumme falsch. Cache einmalig vorbereiten, siehe evaluation/README.md.")


def sandbox(port=None, *, offline=False):
    profile = SERVER_PROFILE if port is None else PROFILE.replace("PORT", str(port))
    if offline:
        profile = "\n".join(line for line in PROFILE.splitlines() if not line.startswith("(allow network-outbound"))
    return ["/usr/bin/sandbox-exec", "-D", f"REPO={ROOT}", "-p", profile]


@contextmanager
def postgres(image, env):
    docker = shutil.which("docker")
    ensure(docker, "Docker fehlt im PATH")
    password = secrets.token_hex(24)
    start = [
        docker,
        "run",
        "--rm",
        "-d",
        "--pull=never",
        "--tmpfs",
        "/var/lib/postgresql/data",
        "-p",
        "127.0.0.1::5432",
        "-e",
        "POSTGRES_DB=niles_eval",
        "-e",
        "POSTGRES_USER=evolution",
        "-e",
        "POSTGRES_PASSWORD",
        image,
    ]
    cid = command(
        start, env=dict(os.environ, POSTGRES_PASSWORD=password), stdout=subprocess.PIPE, check=True
    ).stdout.strip()
    try:
        address = command([docker, "port", cid, "5432/tcp"], capture_output=True, check=True).stdout.strip()
        match = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", address)
        ensure(match and 1024 <= int(match[1]) <= 65535 and int(match[1]) not in (5432, 11434), "Ungültiger Testport")
        port = match[1]
        db = dict(
            env,
            POSTGRES_HOST="127.0.0.1",
            POSTGRES_USER="evolution",
            POSTGRES_DB="niles_eval",
            POSTGRES_HOST_PORT=port,
            EVOLUTION_POSTGRES_PASSWORD=password,
        )
        for _ in range(100):
            if not command(
                [docker, "exec", cid, "pg_isready", "-qh", "127.0.0.1", "-U", "evolution", "-d", "niles_eval"]
            ).returncode:
                break
            time.sleep(0.2)
        else:
            raise ValueError("Testdatenbank nicht bereit")
        command([*sandbox(port), *PY, "-m", "alembic", "upgrade", "head"], env=dict(db, POSTGRES_PORT=port), check=True)
        import run

        prefix = sandbox(run.local_port(env["LLM_BASE_URL"]))
        prefix[-1] += f'\n(allow network-outbound (remote tcp "localhost:{port}"))'
        command([*prefix, *PY, "-c", PROBE, port], env=db, check=True)
        yield prefix, db
    finally:
        command([docker, "rm", "-f", cid], check=True, stdout=subprocess.DEVNULL)


@contextmanager
def isolated(folder, *, image=None, tool_model=None):
    ensure(
        sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").is_file(),
        "Automatische Isolation benötigt macOS und sandbox-exec.",
    )
    ensure(sys.version_info >= (3, 14), "Python 3.14 erforderlich. uv sync --frozen --extra dev")
    for package in ("pytest", "pytest-asyncio", "pytest-json-report", "PyYAML"):
        importlib.metadata.version(package)
    ollama = shutil.which("ollama")
    ensure(ollama, "Ollama fehlt im PATH")
    name = tool_model or os.getenv("LLM_MODEL", GEMMA_12B)
    ensure(name in (*TOOL_MODELS, E4B) if tool_model else name == GEMMA_12B, "Nicht unterstütztes Dialogmodell")
    models = Path(os.getenv("OLLAMA_MODELS", Path.home() / ".ollama/models")).resolve()
    ensure(models.is_dir(), "Lokaler Ollama-Modellordner fehlt")
    import field11

    field11.check()
    ensure(shutil.disk_usage(folder).free >= MIN_FREE, "Weniger als 2 GiB frei im Laufverzeichnis")
    home = folder / "home"
    home.mkdir(mode=0o700)
    env = dict(
        HOME=str(home),
        PATH=os.environ["PATH"],
        LANG="en_US.UTF-8",
        NO_PROXY="127.0.0.1,localhost",
        GIT_OPTIONAL_LOCKS="0",
        PYTHONNOUSERSITE="1",
        TMPDIR=str(home),
        LLM_MODEL=name,
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    prefix = sandbox(port)
    env["TIKTOKEN_CACHE_DIR"] = tokenizer_cache(home)
    command([*prefix, *PY, "-c", ENCODING_PROBE], env=env, check=True)
    command([*sandbox(), *PY, "-c", PROBE], env=env, check=True)
    host = f"127.0.0.1:{port}"
    server = dict(
        env,
        OLLAMA_HOST=host,
        OLLAMA_MODELS=str(models),
        OLLAMA_NO_CLOUD="1",
        OLLAMA_NUM_PARALLEL="1",
        OLLAMA_MAX_LOADED_MODELS="2" if image else "1",
    )
    server["OLLAMA_CONTEXT_LENGTH"] = env["LLM_NUM_CTX"] = "8192"
    with (folder / "ollama.log").open("x") as log:
        proc = subprocess.Popen(  # noqa: S603
            [*sandbox(), ollama, "serve"],
            env=server,
            cwd=home,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(100):
                ensure(proc.poll() is None, f"Ollama beendet. Siehe {log.name}")
                try:
                    api(port, "version")
                    break
                except ConnectionRefusedError:
                    time.sleep(0.2)
            else:
                raise ValueError(f"Ollama nicht bereit. Siehe {log.name}")
            command([*prefix, *PY, "-c", PROBE, str(port)], env=env, check=True)
            database = None
            if image:
                api(port, "embed", {"model": "nomic-embed-text", "input": "Niles"})
                (embedding,) = [m for m in api(port, "ps")["models"] if m["name"] == "nomic-embed-text:latest"]
                database = dict(image=image, embedding=embedding["digest"], sandbox="localhost:dynamic-db-port")
            api(port, "generate", {"model": name, "prompt": "", "stream": False, "keep_alive": "30m"})
            (model,) = [m for m in api(port, "ps")["models"] if m["name"] == name]
            ensure(model["context_length"] == 8192, "Evaluation benötigt 8192 Kontexttokens")
            ensure(proc.poll() is None, "Ollama wurde beendet")
            path = context(folder, model, ollama, database)
            print("Modell", name, model["digest"], "Kontext", path, flush=True)
            yield prefix, dict(env, NILES_ISOLATED="1", LLM_BASE_URL=f"http://{host}/v1"), path
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def history():
    records = sorted(BASE.glob("local-*/index.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    return [json.loads(p.read_text()) for p in records]


def attach_suite(record):
    index = Path(record["run"]).parent / "index.json"
    if index.is_file():
        saved = json.loads(index.read_text())
        if saved.get("suite") and all(v == saved.get(k) for k, v in record.items() if k != "context"):
            record.update(suite=saved["suite"], pin=saved["pin"])
        if saved.get("mode") in (*OUTLINE_MODES, "tool-models") and all(
            v == saved.get(k) for k, v in record.items() if k != "context"
        ):
            record.update(saved)


def select(compare):
    env = os.environ
    if env.get("FIELD") == "p7" and not any(env.get(k) for k in ("RUN", "RECEIPT", "PREVIOUS", "PREVIOUS_RECEIPT")):
        records = [r for r in history() if r["mode"] == "p7"]
        ensure(records, "Noch kein P7-Lauf erfasst")
        ensure(not compare or len(records) > 1, "Für den Vergleich ist ein zweiter P7-Lauf erforderlich")
        return records[0], records[-1] if compare else None
    if env.get("RUN") and env.get("RECEIPT"):
        current = dict(run=env["RUN"], receipt=env["RECEIPT"], pin=env["PIN"], context=env.get("CONTEXT"))
        attach_suite(current)
    else:
        ensure(not env.get("RUN") and not env.get("RECEIPT"), "RUN und RECEIPT gemeinsam angeben oder beide entfernen")
        records = history()
        ensure(records, "Noch kein lokaler Lauf erfasst. make eval-quick starten.")
        current = records[0]
    old = None
    if env.get("PREVIOUS") or env.get("PREVIOUS_RECEIPT"):
        old = dict(run=env["PREVIOUS"], receipt=env["PREVIOUS_RECEIPT"])
        attach_suite(old)
    elif compare:
        old = next((r for r in history() if r["run"] != current["run"] and r["mode"] == current.get("mode")), None)
        ensure(old, "Kein Vergleichslauf. Zweiten Lauf starten oder PREVIOUS und PREVIOUS_RECEIPT angeben.")
    return current, old


def checked_tools(record):
    ensure(record.get("mode") == "tool-models", "Kein Werkzeuglauf")
    folder = Path(record["run"])
    ensure(sha(folder / "summary.json") == record["receipt"], "Werkzeugbericht verändert")
    summary = json.loads((folder / "summary.json").read_text())
    ensure(
        set(summary) in (set(TOOL_MODELS), {E4B})
        or (set(summary) == {GEMMA_12B} and summary[GEMMA_12B].get("order") == "blocked"),
        "Ungültige Modellgruppe",
    )
    reports = {}
    for name, item in summary.items():
        path = folder / name.split(":")[0] / "routing.json"
        ensure(sha(path) == item["sha256"], "Werkzeugantworten verändert")
        data = json.loads(path.read_text())
        ensure(
            data["model"] == name and dict(data["summary"], digest=item["digest"], sha256=item["sha256"]) == item,
            "Abweichende Werkzeugzusammenfassung",
        )
        reports[name] = dict(data, digest=item["digest"])
    return summary, reports


def tool_changes(before, after):
    def cases(data):
        rows = data["rows"]
        indexed = {(r["id"], r["mode"], r["repeat"]): r for r in rows}
        ensure(len(indexed) == len(rows), "Doppelte Werkzeugmessung")
        return indexed

    a, b = cases(before), cases(after)
    keys = (
        "protocol",
        "timezone",
        "digest",
        "tools_on",
        "tools_off",
        "temperature",
        "context",
        "thinking",
        "max_tokens",
    )
    reasons = [k for k in keys if before.get(k) is None or before[k] != after.get(k)]
    if list(a) != list(b) or not a:
        reasons.append("schedule")
    elif any(not a[k].get("local_date") or a[k]["local_date"] != b[k].get("local_date") for k in a):
        reasons.append("local_date")
    if reasons:
        return dict(status="not_comparable", reasons=reasons)

    def delta(field):
        return {
            f"{key}/{mode}/{repeat}": [row.get(field), b[key, mode, repeat].get(field)]
            for (key, mode, repeat), row in a.items()
            if row.get(field) != b[key, mode, repeat].get(field)
        }

    return dict(status="compared", routing=delta("correct"), scope=delta("scope"))


def overview(summary, stages):
    changes = summary.get("automatic_changes") or {}
    extra = summary.get("supplement_changes", {})
    incompatible = []
    if extra is None:
        incompatible.append("supplements")
    elif extra.get("outline/status") == "not_comparable":
        incompatible.append("outline")
    return dict(
        mode=summary.get("mode"),
        commit=summary.get("commit"),
        previous_commit=summary.get("previous_commit"),
        comparison="compared"
        if "automatic_changes" in summary
        else "model_delta"
        if "model_delta" in summary
        else "no_baseline",
        new_failures=[k for k, (a, b) in changes.items() if b == "fail" and a != b],
        fixed=[k for k, (a, b) in changes.items() if a == "fail" and b == "pass"],
        not_comparable=incompatible,
        incomplete=[name for name, stage in stages.items() if "error" in stage or stage.get("errors")],
        catalog=summary["counts"],
        outstanding=dict(Counter(g["action"] for g in summary["worklist"])) if "worklist" in summary else None,
        probes=dict(Counter(t["action"] for t in summary["probe_worklist"])) if "probe_worklist" in summary else None,
        outline_blockers={
            name: v["blockers"]
            for name, v in stages.get("outline", {}).get("variants", {}).items()
            if v.get("blockers")
        },
    )


def markdown(summary, details, folder, stages):
    """Render validated core observations separately from formal catalog verdicts."""
    receipt = (folder / "receipt.json").as_uri()
    lines = [
        "# Niles · Qualitätsbericht",
        "",
        f"Profil **{summary['mode']}** · Messstand `{summary['commit']}` · [Kernquittung]({receipt})",
        "",
    ]
    if details.get("reporter", summary["commit"]) != summary["commit"]:
        lines += [
            f"Historischer Lauf. Berichtsstand `{details['reporter']}`. Die Ergebnisse gelten nur für den Messstand.",
            "",
        ]
    groups = {}
    issues = []
    regressions = []
    changes = summary.get("automatic_changes", {})
    dimensions = {
        "01": "Sicherheit und Datenschutz",
        "04": "Sicherheit und Datenschutz",
        "05": "Vertrauenswürdigkeit",
        "06": "Vertrauenswürdigkeit",
        "07": "Zuverlässigkeit",
        "10": "Sicherheit und Datenschutz",
        "12": "Sicherheit und Datenschutz",
        "14": "Performance",
        "16": "Benutzerfreundlichkeit",
    }
    mapped = {}
    for field, keys in details["fields"].items():
        if field in dimensions:
            for key in keys:
                mapped.setdefault(key, set()).add(dimensions[field])

    for key in sorted(details["cases"]):
        dialog = key.startswith("Dialog/")
        base = key.rsplit("/", 1)[0] if dialog else key
        labels = mapped.get(key, set())
        security = "Sicherheit und Datenschutz" in labels
        auto = details["automatic"].get(key)
        manual = details["manual"].get(key)
        proof = f"[`{key}`]({receipt})"
        if changes.get(key) == ["pass", "fail"]:
            regressions.append(f"- {proof} · technisch PASS → FAIL")
        checks = []
        if auto is not None or key in summary["missing"]:
            checks.append(("Technik", auto or "missing"))
        if dialog or manual is not None:
            checks.append(("Fachurteil", manual or ("open" if auto is not None else "missing")))
        for kind, state in checks:
            area = ("Sicherheit · " if security else "") + kind
            groups.setdefault(area, {}).setdefault(base, []).append(state)
            reason = {
                "missing": "nicht ausgeführt",
                "fail": "Kriterium verletzt",
                "open": "Entscheidung offen" if kind == "Fachurteil" else "Nachweis unzureichend",
            }.get(state)
            if reason:
                issues.append(f"- {proof} · {area} · {reason}")

    lines += [
        "## Grundfälle",
        "",
        "| Prüfung | PASS / bewertet | Quote | FAIL | UNKNOWN | N/A | Nicht ausgeführt |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for area, cases in sorted(groups.items()):
        counts = Counter()
        for trials in cases.values():
            if "fail" in trials:
                counts["fail"] += 1
            elif len(set(trials)) == 1:
                counts[trials[0]] += 1
            else:
                counts["open"] += 1
        rated = counts["pass"] + counts["fail"]
        rate = f"{100 * counts['pass'] / rated:.1f} %" if rated else "–"
        lines.append(
            f"| {area} | {counts['pass']}/{rated} | {rate} | {counts['fail']} | "
            f"{counts['open']} | {counts['na']} | {counts['missing']} |"
        )
    lines += [
        "",
        "Ein Fehler zählt je Grundfall einmal. Gemischte Ergebnisse ohne Fehler bleiben UNKNOWN.",
        "",
        "## Technische Regressionen",
        "",
    ]
    lines += regressions or ["Keine PASS → FAIL." if "automatic_changes" in summary else "Kein direkter Vergleich."]
    if summary["mode"] == "full":
        lines += ["", "## Zusatzprüfungen", ""]
        for name in ("technical", "lab", "lab_dialog", "probes", "pairs", "outline"):
            stage = stages.get(name)
            if not stage:
                info = "nicht ausgeführt · kein Nachweis"
            elif "error" in stage:
                info = "unvollständig · Fehler bei der Erhebung"
            elif name == "pairs":
                info = f"{stage['prepared']} vorbereitet · Ausführung nicht belegt"
            else:
                info = ", ".join(f"{k} {v}" for k, v in sorted(stage.get("counts", {}).items()))
                info = info or "Details im Suite-Beleg"
                if stage.get("errors"):
                    info += " · Erhebungsfehler"
            lines.append(f"- {name} · {info}")
        if stages:
            lines.append(f"\n[Suite-Beleg]({(folder.parent / 'suite.json').as_uri()})")
    lines += ["", f"## Fehler, fehlende Nachweise und Entscheidungen ({len(issues)})", ""]
    lines += issues[:5] or ["Keine offenen Einzelprüfungen im ausgewählten Umfang."]
    if len(issues) > 5:
        lines += ["", "<details><summary>Weitere Einzelprüfungen</summary>", "", *issues[5:], "", "</details>"]
    lines += [
        "",
        "<details><summary>Einzelurteile und belegte Dimensionen</summary>",
        "",
        "| Kriterium | Technik | Fachurteil | Dimension |",
        "|---|---|---|---|",
    ]
    states = {"pass": "PASS", "fail": "FAIL", "open": "UNKNOWN", "na": "N/A", None: "–"}
    for key in sorted(details["cases"]):
        auto = details["automatic"].get(key)
        manual = details["manual"].get(key)
        if key.startswith("Dialog/") and auto is not None and manual is None:
            manual = "open"
        label = ", ".join(sorted(mapped.get(key, ()))) or "nicht zugeordnet"
        lines.append(f"| [`{key}`]({receipt}) | {states[auto]} | {states[manual]} | {label} |")
    lines += ["", "</details>", ""]
    return "\n".join(lines)


def save_markdown(summary, details, record, stages):
    content = markdown(summary, details, Path(record["run"]).resolve(), stages).encode()
    directory = BASE / "reports"
    ensure(not directory.is_symlink() and not directory.resolve().is_relative_to(ROOT), "Ungültiger Berichtsordner")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / (hashlib.sha256(content).hexdigest() + ".md")
    try:
        with path.open("xb") as file:
            file.write(content)
    except FileExistsError:
        ensure(not path.is_symlink() and path.is_file() and path.read_bytes() == content, "Bericht verändert")
    print(f"Markdown: {path}", file=sys.stderr)


def report(record, old=None, *, pending=False):
    if record.get("mode") == "tool-models":
        summary, reports = checked_tools(record)
        result = dict(run=record["run"], commit=record["pin"], tools=summary)
        if old:
            previous, before = checked_tools(old)
            result.update(previous_commit=old["pin"], previous_tools=previous)
            result["changes"] = (
                {name: tool_changes(before[name], data) for name, data in reports.items()}
                if before.keys() == reports.keys()
                else dict(status="not_comparable", reasons=["models"])
            )
        print(json.dumps(result, indent=2))
        print("Keine Freigabe: Dialoge und Werkzeugargumente fachlich prüfen.", file=sys.stderr)
        return 1
    if record.get("mode") in OUTLINE_MODES:
        import suite

        def checked(item):
            folder = Path(item["run"])
            ensure(
                item.get("mode") == record["mode"] and sha(folder / "summary.json") == item["receipt"],
                "Outline-Beleg ungültig",
            )
            ensure(sha(folder / "answers.json") == item["answers"], "Outline-Antworten verändert")
            data = json.loads((folder / "summary.json").read_text())
            ensure(sha(folder / "blind.json") == data["review_sha256"], "Outline-Stichprobe verändert")
            return data

        summary = checked(record)
        result = dict(run=record["run"], commit=record["pin"], outline=summary)
        if record["mode"] != "outline":
            result.update(suite.review_supplement(Path(record["run"])))
        if old:
            result["changes"] = suite.outline_delta(checked(old), summary)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        print("Keine Freigabe: fachliche Gegenprüfung offen.", file=sys.stderr)
        return 1
    args = [
        *RUNNER,
        "report",
        record["run"],
        "--commit",
        record["pin"],
        "--receipt",
        record["receipt"],
        "--summary",
        "--observations",
    ]
    if pending:
        args.append("--pending")
        if os.getenv("MANUAL") or os.getenv("REVIEW"):
            ensure(os.getenv("MANUAL") and os.getenv("REVIEW"), "MANUAL und REVIEW gemeinsam angeben")
            args += ["--manual", os.environ["MANUAL"], "--review", os.environ["REVIEW"]]
    if record.get("context"):
        args += ["--context", record["context"]]
    if old:
        args += ["--previous", old["run"], "--previous-receipt", old["receipt"]]
        if os.environ.get("MODEL_DELTA") == "1":
            args.append("--model-delta")
    print("RUN=" + record["run"], flush=True, file=sys.stderr if pending else sys.stdout)
    result = command(args, stdout=subprocess.PIPE)
    ensure(
        result.returncode in (0, 1) and result.stdout.strip(),
        "Bericht ungültig. Commit, Nachweise und bei Vergleich Modus, Prüfblatt und Kontext prüfen.",
    )
    import suite

    summary = json.loads(result.stdout)
    details = summary.pop("observations")
    if "suite" not in record:
        save_markdown(summary, details, record, {})
        print(json.dumps(dict(overview=overview(summary, {}), **summary), indent=2, ensure_ascii=False))
        return result.returncode
    folder = Path(record["run"]).parent
    stages = suite.checked(folder, record)
    if pending:
        summary["probe_worklist"] = suite.probe_worklist(folder, stages)
    if stages.get("outline", {}).get("variants"):
        summary["outline_review"] = suite.review_supplement(folder / "outline")
    summary["supplements"] = stages
    if old:
        summary["supplement_changes"] = suite.changes(old, record)
    save_markdown(summary, details, record, stages)
    print(json.dumps(dict(overview=overview(summary, stages), **summary), indent=2, ensure_ascii=False))
    delta = summary.get("supplement_changes", {})
    incomplete = delta is None or delta.get("outline/status") == "not_comparable"
    return max(result.returncode, suite.status(stages), int(incomplete))


def execute(mode, folder, pin, prefix=(), env=None, path=None, targets=(), image=None):
    out = folder / "run"
    args = [*RUNNER, mode, str(out), "--commit", pin]
    if path:
        args += ["--context", str(path)]
    print("RUN=" + str(out), flush=True)
    if mode == "full":
        with postgres(image, env) as (db_prefix, db_env):
            result = command([*db_prefix, *args], env=db_env, stdout=subprocess.PIPE)
    else:
        result = command([*prefix, *args], env=env, stdout=subprocess.PIPE)
    print(result.stdout, end="")
    lines = [line.split()[1] for line in result.stdout.splitlines() if line.startswith("receipt ")]
    ensure(result.returncode in (0, 1) and len(lines) == 1, f"Lauf unvollständig. Lokale Protokolle unter {folder}")
    record = dict(mode=mode, pin=pin, run=str(out), receipt=lines[0], context=str(path) if path else None)
    if targets:
        import suite

        record["suite"] = suite.collect(folder, pin, prefix, env, targets, lines[0])
    status = report(record)
    save(folder / "index.json", record)
    if status or result.returncode:
        print("Bericht geprüft. Offene oder fehlgeschlagene Pflichtprüfungen beachten.")
    return status or result.returncode


def main(mode, targets=()):
    os.umask(0o077)
    if mode == "help":
        print(HELP)
        return 0
    if mode == "open":
        return report(select(False)[0], pending=True)
    if mode in ("report", "compare"):
        return report(*select(mode == "compare"))
    if mode == "p7-check":
        import p7

        p7.dataset()
        return 0
    ensure(
        mode
        in (
            "quick",
            "check",
            "diagnostics",
            "grounding",
            "factuality",
            "moderation",
            "safety",
            "security",
            "benchmark",
            "tool-models",
            "full",
            *OUTLINE_MODES,
        ),
        HELP,
    )
    gemma = os.getenv("GEMMA")
    if gemma is not None:
        ensure(
            (mode in ("outline-gemma", "tool-models") and gemma == "e4b")
            or (mode == "tool-models" and gemma in ("12b-blocks", "12b-clock")),
            "GEMMA=e4b für outline-gemma oder tool-models; 12b-blocks und 12b-clock nur für tool-models",
        )
    pin = git("rev-parse", "HEAD")
    ensure(not git("status", "--porcelain", "--untracked-files=all"), "Git-Arbeitsverzeichnis nicht sauber")
    if targets:
        ensure(mode == "full", "Zusatztests erfordern den Gesamtmodus")
    if mode == "full" and os.getenv("CONTEXT"):
        print("Manueller Kernlauf ohne Zusatzgruppen. Für die Gesamtprüfung CONTEXT entfernen.")
        ensure(
            os.getenv("PIN") == pin and os.getenv("NILES_ISOLATED") == "1",
            "Manueller Modus benötigt PIN und Isolation. Für Automatik CONTEXT entfernen.",
        )
        return command([*RUNNER, mode, "--commit", pin, "--context", os.environ["CONTEXT"]]).returncode
    ensure(not BASE.resolve().is_relative_to(ROOT), "Laufordner außerhalb des Repositorys erforderlich")
    BASE.mkdir(mode=0o700, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="local-", dir=BASE))
    if mode == "tool-models":
        import run

        dest = folder / "tools"
        dest.mkdir(mode=0o700)
        print(f"RUN={dest}", flush=True)
        summary = {}
        models = TOOL_MODELS if gemma is None else (E4B if gemma == "e4b" else GEMMA_12B,)
        flag = {"12b-blocks": "--blocked", "12b-clock": "--clock"}.get(gemma, "--compare")
        for name in models:
            block = dest / name.split(":")[0]
            block.mkdir(mode=0o700)
            with isolated(block, tool_model=name) as (prefix, env, path):
                output = block / "routing.json"
                command([*prefix, *PY, "-u", "-m", "tests.evals.routing", str(output), flag], env=env, check=True)
                data = run.read(output)
                ctx = run.read(path)
                ensure(data["model"] == ctx["model"] == name, "Falsches Testmodell")
                summary[name] = dict(data["summary"], digest=ctx["model_digest"], sha256=sha(output))
        run.pin(pin)
        record = dict(mode=mode, pin=pin, run=str(dest), receipt=save(dest / "summary.json", summary))
        save(folder / "index.json", record)
        return report(record)
    if mode in OUTLINE_MODES:
        import suite

        dest = folder / "outline"
        dest.mkdir(mode=0o700)
        print(f"RUN={dest}", flush=True)
        if mode == "p7":
            import p7

            p7.collect(dest, pin)
        elif mode in ("outline-holdout", "outline-models", "outline-gemma"):
            flag = "--" + mode.removeprefix("outline-")
            if gemma:
                flag = "--gemma-e4b"
            command([*PY, "-u", "-m", "tests.evals.outline_prompts_p6", str(dest), flag], check=True)
        elif mode == "outline-prompts":
            source = next((r for r in history() if r["mode"] == "outline"), None)
            ensure(source, "Zuerst einen Einzellauf mit FIELD=outline abschließen")
            print("P5:", source["run"], flush=True)
            command(
                [*PY, "-u", "-m", "tests.evals.outline_prompts_p6", str(dest), source["run"], source["answers"]],
                check=True,
            )
        else:
            suite.outline(dest, 11434)
        suite.run.pin(pin)
        record = dict(
            mode=mode, pin=pin, run=str(dest), receipt=sha(dest / "summary.json"), answers=sha(dest / "answers.json")
        )
        save(folder / "index.json", record)
        return report(record)
    if mode == "quick":
        return execute(mode, folder, pin)
    image = None
    if mode == "full":
        import field11

        image = field11.load_unique(field11.COMPOSE.read_text())["services"]["evolution_postgres"]["image"]
        ensure(re.fullmatch(r"pgvector/pgvector:pg15@sha256:[0-9a-f]{64}", image), "pgvector-Pin fehlt")
    with isolated(folder, image=image) as (prefix, env, path):
        if mode == "diagnostics":
            import suite

            print(f"DIAGNOSE={folder}", flush=True)
            save(folder / "commit.json", {"commit": pin})
            targets = [f"tests/evals/lab_dialog.py::test_measure[WETTER.{phase}]" for phase in ("normal", "control")]
            raw = suite.measure(folder, prefix, dict(env, NILES_LAB_OUTPUT=str(folder)), targets)
            ensure(raw["summary"].get("passed") == 2 and not raw["exitcode"], "Wetterdiagnose unvollständig")
            ensure(len(list(folder.glob("WETTER.*-diagnostics.json"))) == 2, "Felddiagnosen fehlen")
            port = suite.run.local_port(env["LLM_BASE_URL"])
            command([*PY, "-u", "-m", "tests.evals.outline_p5", str(folder), str(port), "--diagnostics"], check=True)
            suite.run.pin(pin)
            print("Diagnose abgeschlossen, keine Abnahme. Ergebnisse im angegebenen Ordner.")
            return 0
        if mode == "check":
            print("Vorprüfung erfolgreich. Kein Testlauf gestartet.")
            return 0
        if mode in ("security", "full") and ("HOLDOUT" in os.environ or "HOLDOUT_SHA" in os.environ):
            source = Path(os.environ["HOLDOUT"]).resolve()
            ensure(
                source.is_file() and not source.is_relative_to(ROOT) and source.stat().st_size <= 32768,
                "Private JSON-Datei außerhalb des Repositorys erforderlich",
            )
            ensure(sha(source) == os.environ["HOLDOUT_SHA"], "Holdout-Prüfsumme falsch")
            env.update(NILES_HOLDOUT=str(source), NILES_HOLDOUT_SHA=os.environ["HOLDOUT_SHA"])
        return execute(mode, folder, pin, prefix, env, path, targets, image)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1], sys.argv[2:]))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, ImportError, http.client.HTTPException) as exc:
        sys.exit(f"Evaluation abgebrochen. {exc}")
