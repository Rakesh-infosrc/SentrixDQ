"""Audit latest rule execution results for user_session_summary."""
from __future__ import annotations

import json
from pathlib import Path

TABLE = "workspace.synthetic_data.user_session_summary"
CONN = "c4fce040-f105-40dd-ab85-7eee34d4fe09"


def main() -> None:
    cfg_path = Path(__file__).resolve().parents[1] / "data" / "databricks_table_configs.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    rules = None
    for tc in cfg["table_configs"]:
        if tc["table_name"] == TABLE:
            rules = tc["config_json"]["rules"]
            break
    if not rules:
        print(f"No rules found for {TABLE}")
        return

    print(f"Table: {TABLE}")
    print(f"Total rules: {len(rules)}")
    passed = [r for r in rules if r.get("last_status") == "PASS"]
    failed = [r for r in rules if r.get("last_status") == "FAIL"]
    print(f"Executed: {len(passed) + len(failed)} | PASS: {len(passed)} | FAIL: {len(failed)}")
    print()

    print("=== ALL RULES ===")
    for r in sorted(rules, key=lambda x: x["rule_id"]):
        av = r.get("last_actual_value") or {}
        status = r.get("last_status", "?")
        print(f"{r['rule_id']:6} {status:4}  {r.get('rule_name', '')[:50]}")
        if status == "FAIL":
            if "unexpected_count" in av:
                print(f"       rows_failed={av.get('unexpected_count')} / {av.get('element_count')}")
            elif "observed_value" in av:
                print(f"       observed={av.get('observed_value')}")
            elif "missing_columns" in av:
                print(f"       missing={av.get('missing_columns')}")

    # Verify drilldown API if backend is up
    try:
        import urllib.request

        base = "http://localhost:8002"
        hist_url = (
            f"{base}/history/table/{TABLE}?datasource=databricks&connection_id={CONN}&limit=30"
        )
        with urllib.request.urlopen(hist_url, timeout=120) as resp:
            history = json.loads(resp.read().decode())
        if not history:
            print("\n(No history rows from API)")
            return
        latest_run = history[0]["run_id"]
        run_rules = {h["rule_id"]: h["status"] for h in history if h["run_id"] == latest_run}
        print(f"\n=== DRILLDOWN CHECK (run_id={latest_run}) ===")
        mismatches = []
        for rule_id, timeline_status in sorted(run_rules.items()):
            detail_url = (
                f"{base}/history/run/{latest_run}?rule_id={rule_id}"
                f"&datasource=databricks&connection_id={CONN}"
            )
            with urllib.request.urlopen(detail_url, timeout=120) as resp:
                detail = json.loads(resp.read().decode())
            detail_status = str(detail.get("status", "")).lower()
            tl = str(timeline_status).lower()
            ok = (tl == detail_status) or (tl == "success" and detail_status == "success") or (
                tl in ("failed", "fail") and detail_status in ("failed", "fail")
            )
            if not ok:
                mismatches.append((rule_id, timeline_status, detail_status))
        if mismatches:
            print(f"MISMATCHES: {len(mismatches)}")
            for rule_id, tl, det in mismatches:
                print(f"  {rule_id}: timeline={tl} drilldown={det}")
        else:
            print(f"All {len(run_rules)} rule drilldowns match timeline status.")
    except Exception as exc:
        print(f"\n(API drilldown check skipped: {exc})")


if __name__ == "__main__":
    main()
