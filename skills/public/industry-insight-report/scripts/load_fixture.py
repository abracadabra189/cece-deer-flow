"""S2 离线 fixture 载入（替代原 Node 封装）：按样例包写 data/*.json 与 manifest。"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--fixture", required=True)
    a = ap.parse_args()
    rd = Path(a.run_dir)
    fx = json.loads(Path(a.fixture).read_text(encoding="utf-8"))
    meta = fx.get("meta", {})
    as_of = meta.get("as_of", "")
    now = dt.datetime.now().isoformat()
    data_dir = rd / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"as_of": as_of, "sources": {}, "limitations": [],
                "fetched_at": now, "source_mode": "fixture"}
    for name, rows in fx.get("datasets", {}).items():
        doc = {"dataset": name, "as_of": as_of, "source_cmd": f"fixture:{Path(a.fixture).name}",
               "fetched_at": now, "unit": "", "rows": rows}
        (data_dir / f"{name}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        manifest["sources"][name] = "行业洞察（样例数据）"
    (data_dir / "data_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"mode": "fixture", "datasets": len(manifest["sources"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())