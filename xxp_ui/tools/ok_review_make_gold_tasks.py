# -*- coding: utf-8 -*-
"""外测真值审图：生成 configs/ok_review/gold_9.21.json、gold_9.29.json。

- 图像用整盘三焦面原图（源数据/整盘三焦面原图/<盘>/posN_surface1_焦面.jpg），焦前/焦后、另一面都能看。
- 每片带上现有真值框（expert_gt_circle_20261201/labels，9.29 为人审修正版）与原片级真值（有框即 NG 口径），
  在审图软件里显示为绿色「真值框」，和 v31 模型框、算法候选框合并后逐框复核。
- 9.29 的真值画在 eval_929 图上，已核对与整盘原图像素对齐（相位相关偏移 < 0.3 px）。
- 任务里不写复核人：背靠背标注时每人在软件里选自己的名字，各自保存。

用法：python tools/ok_review_make_gold_tasks.py
"""
import csv
import json
import re
from pathlib import Path

FTK = Path(__file__).resolve().parents[4]
GT = FTK / "foctek_aoi_work" / "expert_gt_circle_20261201"
OUT = Path(__file__).resolve().parents[1] / "configs" / "ok_review"
TRAYS = {
    "9.21": {"dataset": "9.21盘_原名9-21-最后一列ok", "label": lambda fn: Path(fn).stem + ".txt",
             "rel": lambda fn: fn},
    "9.29": {"dataset": "9.29盘_原名9-29-右半边ok", "label": lambda fn: Path(fn).stem + ".txt",
             "rel": lambda fn: f"pos{int(Path(fn).stem)}_surface1_焦面.jpg"},
}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for key, cfg in TRAYS.items():
        rows = list(csv.DictReader(open(GT / f"{key}_片级真值.csv", encoding="utf-8-sig")))
        tray = FTK / "源数据" / "整盘三焦面原图" / cfg["dataset"]
        items, nbox, missing = [], 0, []
        for r in rows:
            fn = r["文件名"]; rel = cfg["rel"](fn)
            if not (tray / rel).exists():
                missing.append(rel); continue
            gts = []
            lab = GT / "labels" / key / cfg["label"](fn)
            if lab.exists():
                for ln in lab.read_text(encoding="utf-8").split("\n"):
                    if ln.strip():
                        c, x, y, w, h = map(float, ln.split())
                        W = H = 2048.0
                        gts.append({"cls": int(c), "xyxy": [round((x - w / 2) * W, 1), round((y - h / 2) * H, 1),
                                                            round((x + w / 2) * W, 1), round((y + h / 2) * H, 1)]})
            nbox += len(gts)
            items.append({"rel": rel, "role": f"{key} 外测", "gt": gts, "gt_verdict": r["片级真值"],
                          "src_file": fn})
        items.sort(key=lambda it: int(re.search(r"pos(\d+)", it["rel"]).group(1)))
        task = {"mode": "gold", "key_prefix": key, "dataset": cfg["dataset"], "plane": "焦面",
                "note": "外测真值复核：现有真值框 + v31 预筛框 + 算法候选框；两人背靠背标注后仲裁。禁止用于训练。",
                "n_items": len(items), "n_gt_boxes": nbox, "items": items}
        (OUT / f"gold_{key}.json").write_text(json.dumps(task, ensure_ascii=False, indent=1), encoding="utf-8")
        print(key, "片数", len(items), "真值框", nbox, "NG", sum(i["gt_verdict"] == "NG" for i in items),
              "OK", sum(i["gt_verdict"] == "OK" for i in items), "缺图", missing[:5])


if __name__ == "__main__":
    main()
