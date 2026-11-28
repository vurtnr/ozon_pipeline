#!/usr/bin/env python3
"""单品重测工具（pilot）：seerfar 缓存选首个过闸候选，卖点分析链产 spec
（品类词/徽章机械填充），按六图规格生图。

user-decided 2026-11-16 转向：产品就是产品——移除 VL 电影感视觉方向（style-v1 割裂），
改follow linkpix-skills 生图规则（产品主体、干净浅色、沉稳实用、未知留空）；
规格/尺寸从 seerfar 返回获取。prompts/style-refs/ 参考图存档不再进提示词。

用法:
    python3 style_optimizer.py pilot [index] [source_image]   # 单品全槽生图重测；source_image 覆盖 I2I 源图
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from runtime import ROOT


def _pilot(index: int | None, source_override: str | None = None) -> None:
    import sqlite3
    import content_agent as CA
    import image_worker as IW
    import select_from_pool as SFP
    con = sqlite3.connect(ROOT / "data/pipeline.db")
    recs = []
    for (rj,) in con.execute("SELECT response_json FROM seerfar_cache"):
        recs += json.loads(rj)["data"].get("records") or []
    picked = None
    for i, r in enumerate(recs):
        if index is not None and i != index:
            continue
        cid = str(((r.get("categoryInfo") or {}).get("fullCategoryId") or [""])[-1])
        cat = CA.lookup_category(cid)
        if cat and SFP.evaluate_records([r])[0]:
            picked = (r, cat, cid)
            break
    if not picked:
        sys.exit("缓存无可用 pilot 候选")
    r, cat, cid = picked
    spec = CA.llm_spec(r.get("title") or "", "", cat, r.get("title") or "", seerfar=r)
    spec["_meta"] = {"query": r.get("title") or "", "categoryId": cid, "title1688": "",
                     "llm": "qwen-plus", "prompt_version": IW.SIX_IMAGE_VERSION}
    CA.apply_mechanical(spec, cat, r, dims=CA.parse_dims(r.get("dimension")))
    problems = CA.validate(spec, sources=[cat["pathRu"], r.get("title") or "",
                                          CA.seerfar_specs_text(r)])
    spec["_meta"]["validation"] = problems or "pass"
    if problems:
        spec["need_confirm"] = True
    src = source_override or r.get("imageUrl")
    out = ROOT / "data/gen" / f"pilot-{r['sku']}"
    out.mkdir(parents=True, exist_ok=True)
    spec_path = out / "spec.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[pilot] sku={r['sku']} specs={CA.seerfar_specs_text(r) or '无'} -> {out}",
          file=sys.stderr)
    IW.generate_slots(str(spec_path), src, out)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "pilot":
        _pilot(int(args[1]) if len(args) > 1 else None,
               args[2] if len(args) > 2 else None)
    else:
        sys.exit(__doc__)
