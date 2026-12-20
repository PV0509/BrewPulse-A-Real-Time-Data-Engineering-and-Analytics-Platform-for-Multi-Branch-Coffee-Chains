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
    status, _ = request("PUT", f"/connectors/{name}/config", config)
    print(f"Connector {name}: {'created' if status == 201 else 'updated'} (HTTP {status})")
    for _ in range(30):
        try:
            _, state = request("GET", f"/connectors/{name}/status")
            tasks = [t["state"] for t in state.get("tasks", [])]
            print(f"  connector={state['connector']['state']} tasks={tasks}")
            if tasks and all(t == "RUNNING" for t in tasks):
                return
            if any(t == "FAILED" for t in tasks):
                print(json.dumps(state, indent=2))
                sys.exit(1)
        except urllib.error.HTTPError:
            pass
        time.sleep(2)


if __name__ == "__main__":
    main()
