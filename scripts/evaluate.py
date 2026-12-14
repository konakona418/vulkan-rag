#!/usr/bin/env python3
"""Run the fixed questions against a configured service. Explicit execution can incur API costs."""
import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path


def request(base, path, data=None):
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(base.rstrip("/") + "/api" + path, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as response:
        raw = response.read().decode()
        return raw if "text/event-stream" in response.headers.get("Content-Type", "") else json.loads(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--questions", type=Path, default=Path("eval/questions.json"))
    parser.add_argument("--output", type=Path, default=Path("data/evaluation.json"))
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--ids", default="", help="Comma separated question IDs; default all")
    args = parser.parse_args()
    cases = json.loads(args.questions.read_text())["cases"]
    if args.ids:
        selected = set(args.ids.split(","))
        cases = [case for case in cases if case["id"] in selected]
    if not args.execute:
        print(f"Selected {len(cases)} cases. Pass --execute to call configured services; history questions make additional requests.")
        return
    status = request(args.base_url, "/status")
    if not status["generation"]["configured"] or not status["embedding"]["configured"] or not status["knowledge"]["ready"]:
        raise SystemExit("Configure model services and import documents before evaluation.")
    results = {"service_status": status, "cases": []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for case in cases:
        conversation = request(args.base_url, "/conversations", {
            "title": f"验收 {case['id']}", "target_version": case["target_version"], "extensions": case["extensions"]})
        start = time.monotonic()
        try:
            for question in [*case.get("history", []), case["question"]]:
                request(args.base_url, f"/conversations/{conversation['id']}/messages", {"content": question})
            messages = request(args.base_url, f"/conversations/{conversation['id']}/messages")
            result = {"id": case["id"], "conversation_id": conversation["id"], "messages": messages,
                      "seconds": round(time.monotonic() - start, 3), "human_pass": None,
                      "human_notes": "", "checks": case["checks"]}
        except (urllib.error.URLError, TimeoutError):
            result = {"id": case["id"], "conversation_id": conversation["id"],
                      "error": "Service request failed; inspect this conversation before retrying.", "human_pass": None}
        results["cases"].append(result)
        args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
        print(f"Recorded {case['id']}; human semantic review pending.")


if __name__ == "__main__":
    main()
