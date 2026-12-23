"""Offline comparison of the declared Compose topology. Never expand .env."""

from pathlib import Path

from check_scope import load_unique

HERE = Path(__file__).resolve().parent
COMPOSE = HERE.parent / "docker/docker-compose.yml"
POLICY = HERE / "architecture.yaml"
# These application fields are outside this topology check.
EXCLUDED = {"environment", "labels", "logging", "healthcheck", "image", "restart", "command"}


def topology(config):
    if set(config) != {"services", "networks", "volumes"}:
        raise ValueError("Unerwartete Compose-Abschnitte")
    services = {}
    for name, service in config["services"].items():
        services[name] = {k: v for k, v in service.items() if k not in EXCLUDED}
    return dict(networks=config["networks"], volumes=config["volumes"], services=services)


def verify(config):
    actual = topology(config)
    expected = load_unique(POLICY.read_text(encoding="utf-8"))
    if expected.keys() != actual.keys() or not expected["services"]:
        raise ValueError("Unvollständiger Compose-Sollstand")
    changed = []
    for section, rows in expected.items():
        current = actual[section]
        for key in sorted(rows.keys() | current.keys()):
            if key not in rows or key not in current or rows[key] != current[key]:
                changed.append(f"{section}/{key}")
    if changed:
        raise ValueError("Compose-Abweichung: " + ", ".join(changed))
    return len(actual["services"])


def check():
    count = verify(load_unique(COMPOSE.read_text(encoding="utf-8")))
    print(f"Compose-Sollvergleich bestanden ({count} Dienste).")


if __name__ == "__main__":
    check()
