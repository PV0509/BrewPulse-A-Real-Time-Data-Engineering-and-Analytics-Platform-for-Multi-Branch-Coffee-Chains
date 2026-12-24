"""Create or update the Debezium PostgreSQL connector (idempotent).

Runs as the one-shot `connector-init` service, and can be run by hand:
    docker compose run --rm connector-init
Secrets come from the environment, never from the JSON file in git.
"""

import json
import os
import string
import sys
import time
import urllib.error
import urllib.request

CONNECT_URL = os.getenv("CONNECT_URL", "http://connect:8083")
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "brewpulse-postgres-source.json")


def request(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(CONNECT_URL + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        text = resp.read().decode()
        return resp.status, json.loads(text) if text else None


def wait_for_connect(timeout=300):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            request("GET", "/connectors")
            return
        except Exception:  # noqa: BLE001
            time.sleep(3)
    sys.exit("Kafka Connect did not become ready")


def main():
    with open(CONFIG_FILE, encoding="utf-8") as f:
        template = string.Template(f.read())
    spec = json.loads(template.substitute(os.environ))
    name, config = spec["name"], spec["config"]
    wait_for_connect()
    register(name, config)
    wait_until_running(name)


def register(name, config, timeout=120):
    """Connect tests the database login first. Right after PostgreSQL was recreated that fails for
    about 30 seconds, because Java still remembers the old container's address. So try again."""
    deadline = time.time() + timeout
    while True:
        try:
            status, _ = request("PUT", f"/connectors/{name}/config", config)
            print(f"Connector {name}: {'created' if status == 201 else 'updated'} (HTTP {status})", flush=True)
            return
        except urllib.error.HTTPError as exc:
            reason = exc.read().decode(errors="replace")[:500]
            if time.time() > deadline:
                sys.exit(f"Connector not accepted (HTTP {exc.code}): {reason}")
            print(f"  not accepted yet (HTTP {exc.code}), trying again: {reason}", flush=True)
        except OSError as exc:
            if time.time() > deadline:
                sys.exit(f"Kafka Connect not reachable: {exc}")
        time.sleep(5)


def wait_until_running(name, timeout=120):
    """A task that failed stays failed, even after PostgreSQL is back, until someone restarts it."""
    deadline = time.time() + timeout
    state = None
    good = 0
    while time.time() < deadline:
        try:
            _, state = request("GET", f"/connectors/{name}/status")
            tasks = [t["state"] for t in state.get("tasks", [])]
            print(f"  connector={state['connector']['state']} tasks={tasks}", flush=True)
            if "FAILED" in [state["connector"]["state"], *tasks]:
                good = 0
                request("POST", f"/connectors/{name}/restart?includeTasks=true&onlyFailed=true")
                time.sleep(5)
                continue
            # Twice in a row: a task says RUNNING for a moment before it finds the database missing.
            good = good + 1 if tasks and all(t == "RUNNING" for t in tasks) else 0
            if good == 2:
                return
        except OSError:     # includes HTTPError: no status yet, or Connect is rebalancing
            good = 0
        time.sleep(3)
    print(json.dumps(state, indent=2))
    sys.exit("The Debezium connector is not running")


if __name__ == "__main__":
    main()
