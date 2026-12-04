# -*- coding: utf-8 -*-
"""OK 片复核：生成两名复核人的任务文件 configs/ok_review/assignment_<复核人>.json。

- 只复核焦面图（焦前/焦后在界面里作参照）。
- 8 次采集交错分配，每人 4 次；再从对方任务中按固定哈希抽约 5% 作为「重叠」，两人都审，用于一致性统计。
- 每张图标出它在现有数据中的用途（v3 已注入训练 / 复判训练负样本 / 复判验证 / OK174 外测 / 重拍）。

用法：python tools/ok_review_make_assignment.py   （默认数据在 …\\FTK\\光学表面瑕疵检测数据集_ok）
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path

FTK = Path(__file__).resolve().parents[4]  # xxp_ui/tools → …\FTK
OUT = Path(__file__).resolve().parents[1] / "configs" / "ok_review"
PLANE = "焦面"

SPLIT = {
    "学生A": ["2026-10-27-16-30-39", "2026-10-28-17-27-31", "2026-10-28-18-50-09", "2026-10-28-19-51-12"],
    "学生B": ["2026-10-27-17-21-05", "2026-10-28-18-16-03", "2026-10-28-19-19-33", "2026-10-28-20-14-08"],
}
ROLE_CN = {"train_neg": "复判训练负样本(train_neg)", "val_neg": "复判验证(val_neg)",
           "heldout_ok_eval": "OK174外测(禁止训练)", "mine_extra": "v3同片重拍(复判挖掘)"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ok-root", default=str(FTK / "光学表面瑕疵检测数据集_ok"))
    ap.add_argument("--manifest", default=str(FTK / "foctek_aoi_work" / "ok_pool_20261103" / "manifest.csv"))
    ap.add_argument("--overlap-pct", type=int, default=5)
    a = ap.parse_args()
    root = Path(a.ok_root)
    roles = {}
    if Path(a.manifest).exists():
        for r in csv.DictReader(open(a.manifest, encoding="utf-8-sig")):
            roles[(r["session"], r["stem"])] = ROLE_CN.get(r["split"], r["split"])

    def items_for(sessions):
        out = []
        for s in sessions:
            d = root / s / PLANE
            for p in sorted(d.iterdir(), key=lambda x: int(x.stem)):
                role = roles.get((s, p.stem)) or ("v3已注入训练" if s.startswith("2026-10-27") else "未登记")
                out.append({"rel": f"{s}/{PLANE}/{p.name}", "session": s, "stem": p.stem, "role": role})
        return out

    def in_overlap(rel):
        return int(hashlib.md5(rel.encode("utf-8")).hexdigest(), 16) % 100 < a.overlap_pct

    own = {k: items_for(v) for k, v in SPLIT.items()}
    OUT.mkdir(parents=True, exist_ok=True)
    for name, other in (("学生A", "学生B"), ("学生B", "学生A")):
        items = [dict(x, overlap=in_overlap(x["rel"]), owner=name) for x in own[name]]
        items += [dict(x, overlap=True, owner=other) for x in own[other] if in_overlap(x["rel"])]
        task = {"reviewer": name, "dataset": "光学表面瑕疵检测数据集_ok", "plane": PLANE,
                "sessions": SPLIT[name], "overlap_pct": a.overlap_pct, "n_items": len(items),
                "n_overlap": sum(x["overlap"] for x in items), "items": items}
        (OUT / f"assignment_{name}.json").write_text(json.dumps(task, ensure_ascii=False, indent=1), encoding="utf-8")
        print(name, "共", len(items), "张，其中重叠", task["n_overlap"], "张")


if __name__ == "__main__":
    main()
