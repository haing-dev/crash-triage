"""Fund Tracker site (own Cloudflare Worker 'fund-tracker', whole site behind the owner password):
fundsite/web + data/<book>.json from data/<dir>/funds.json of each book in pipeline/funds.py -> fundsite_out/."""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "fundsite_out"
BOOKS = {"biotech": "funds", "resources": "funds_resources", "energy": "funds_energy",
         "financials": "funds_financials", "tech": "funds_tech", "special": "funds_special", "generalist": "funds_generalist"}

if OUT.exists():
    shutil.rmtree(OUT)
pub = OUT / "public"
shutil.copytree(ROOT / "fundsite" / "web", pub)
(pub / "data").mkdir()
for book, d in BOOKS.items():
    src = ROOT / "data" / d / "funds.json"
    j = json.loads(src.read_text()) if src.exists() else {"book": book, "pending": "not built yet"}
    (pub / "data" / f"{book}.json").write_text(json.dumps(j, separators=(",", ":")))
shutil.copy(ROOT / "fundsite" / "worker.js", OUT / "worker.js")
(OUT / "wrangler.jsonc").write_text(json.dumps({
    "name": "fund-tracker", "main": "worker.js", "compatibility_date": "2026-10-01", "workers_dev": True,
    "preview_urls": False,
    "assets": {"directory": "./public", "binding": "ASSETS", "not_found_handling": "single-page-application",
               "run_worker_first": True}}, indent=1))
print("fund site:", sorted(p.name for p in (pub / "data").iterdir()))
