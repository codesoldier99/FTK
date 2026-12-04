# -*- coding: utf-8 -*-
"""OK 片复核：合并两名复核人的结果，统计一致性，产出清单。

用法：
  python tools/ok_review_merge.py --review-dir …\\FTK\\OK片复核\\reviews --ok-root …\\FTK\\光学表面瑕疵检测数据集_ok

输出（<review-dir>/merged/）：
  片级汇总.csv            每张图各复核人的结论与最终结论（两人不一致 → 「分歧」）
  一致性报告.txt          重叠样本上的片级、框级一致率与 Cohen's κ；按用途统计的缺陷率
  合格负样本清单.txt      最终结论为「合格·可作负样本」的图（相对路径）
  真缺陷清单.csv          所有真缺陷框（模型框 + 人工补框）
  yolo_labels/…txt        真缺陷图的 YOLO 标签（0 麻点 / 1 崩边 / 2 划痕）
  物理复核清单.csv        需物理复核的图、看不清的框、两人分歧的图
"""
import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from window import ok_review_engine as E  # noqa: E402


def _kfmt(k):
    return "无法计算（所有结论都属同一类）" if k is None else f"{k:.3f}"


def kappa(pairs):
    pairs = [(a, b) for a, b in pairs if a and b]
    n = len(pairs)
    if n == 0:
        return None, 0, None
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    k = None if pe >= 1 else (po - pe) / (1 - pe)
    return k, n, po


def main():
    ftk = Path(__file__).resolve().parents[4]
    ap = argparse.ArgumentParser()
    ap.add_argument("--review-dir", default=str(ftk / "OK片复核" / "reviews"))
    ap.add_argument("--ok-root", default=str(ftk / "光学表面瑕疵检测数据集_ok"))
    ap.add_argument("--pre-dir", default=str(ftk / "OK片复核" / "prescreen_v31_c010"))
    a = ap.parse_args()
    rdir = Path(a.review_dir); out = rdir / "merged"; out.mkdir(parents=True, exist_ok=True)

    revs = {}
    for f in sorted(rdir.glob("review_*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        revs[d.get("reviewer") or f.stem[7:]] = d.get("items", {})
    arb = revs.pop("仲裁", {})          # 仲裁记录：不参与一致性统计，作为最终结论
    if not revs:
        print("没有找到 review_*.json"); return
    names = sorted(revs)
    print("复核人：", names)

    all_rel = sorted(set().union(*[set(v) for v in revs.values()]))
    final, rows, recheck = {}, [], []
    for rel in all_rel:
        vs = {n: revs[n].get(rel, {}).get("verdict") for n in names}
        given = {n: v for n, v in vs.items() if v}
        if not given:
            continue
        uniq = set(given.values())
        fv = uniq.pop() if len(uniq) == 1 else "disagree"
        if arb.get(rel, {}).get("verdict"):
            fv = arb[rel]["verdict"]          # 有仲裁就以仲裁为准
        final[rel] = fv
        role = next((revs[n][rel].get("role", "") for n in names if rel in revs[n]), "")
        notes = " | ".join(f"{n}:{revs[n][rel].get('note', '')}" for n in names if rel in revs[n] and revs[n][rel].get("note"))
        if arb.get(rel, {}).get("note"):
            notes += f" | 仲裁:{arb[rel]['note']}"
        src_rec = arb.get(rel) or next((revs[n][rel] for n in names if rel in revs[n]), {})
        spec = (src_rec.get("spec") or {})
        spec_txt = "" if not spec else ("—" if spec.get("ng") is None else ("NG" if spec["ng"] else "OK"))
        rows.append([rel, role] + [E.VERDICT_CN.get(vs[n], "") for n in names]
                    + ["两人分歧" if fv == "disagree" else E.VERDICT_CN.get(fv, ""), spec_txt,
                       "；".join(spec.get("reasons", [])[:3]), src_rec.get("gt_verdict") or "", notes])
        if fv in ("recheck", "disagree"):
            recheck.append([rel, "片级", "两人分歧" if fv == "disagree" else "需物理复核", "", notes])

    with open(out / "片级汇总.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f); w.writerow(["图像", "用途"] + names + ["最终结论", "规格判定", "规格原因", "原外测真值", "备注"]); w.writerows(rows)
    (out / "合格负样本清单.txt").write_text("\n".join(r for r, v in final.items() if v == "clean") + "\n", encoding="utf-8")
    # 预筛无框、又没被抽检到的图：没人看过，单独列出（抽检结果可用来估计其中漏检率）
    pre_dir = Path(a.pre_dir)
    unseen = []
    for f in sorted((Path(__file__).resolve().parents[1] / "configs" / "ok_review").glob("assignment_*.json")):
        for it in json.loads(f.read_text(encoding="utf-8"))["items"]:
            r = it["rel"]
            if r in final or r in unseen:
                continue
            pre = E.load_prescreen(pre_dir, r)
            if pre is not None and not pre["boxes"]:
                unseen.append(r)
    (out / "预筛无框_未人工复核清单.txt").write_text("\n".join(unseen) + "\n", encoding="utf-8")
    spot = [r for r in final if (E.load_prescreen(pre_dir, r) or {"boxes": [1]})["boxes"] == []]
    spot_def = sum(final[r] == "defect" for r in spot)

    # 真缺陷框 → 清单 + YOLO 标签（以第一位给出该框结论的复核人为准；分歧图也输出，便于复核）
    ylab = out / "yolo_labels"; ndef = 0
    with open(out / "真缺陷清单.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f); w.writerow(["图像", "复核人", "框编号", "来源", "结论", "x1", "y1", "x2", "y2", "备注", "最终片级结论"])
        for rel in all_rel:
            seen, lines = set(), []
            for n in (["仲裁"] if rel in arb else names):   # 仲裁过的图只取仲裁后的框
                rec = arb.get(rel) if n == "仲裁" else revs[n].get(rel)
                if not rec:
                    continue
                for b in rec.get("boxes", []):
                    if b.get("label") == "unsure":
                        recheck.append([rel, "框", f"{n} 看不清", ",".join(str(round(v)) for v in b["xyxy"]), b.get("note", "")])
                    if b.get("label") not in E.DEFECT_KEYS:
                        continue
                    key = (b.get("id"), tuple(round(v) for v in b["xyxy"]))
                    if key in seen:
                        continue
                    seen.add(key); ndef += 1
                    x1, y1, x2, y2 = b["xyxy"]
                    w.writerow([rel, n, b.get("id"), "+".join(E.SRC_CN.get(x, str(x)) for x in (b.get("srcs") or [b.get("src")])),
                                E.BOX_LABEL_CN[b["label"]], x1, y1, x2, y2, b.get("note", ""), E.VERDICT_CN.get(final.get(rel), "两人分歧")])
                    W = H = 2048.0
                    lines.append(f"{E.DEFECT_KEYS[b['label']]} {(x1 + x2) / 2 / W:.6f} {(y1 + y2) / 2 / H:.6f} "
                                 f"{(x2 - x1) / W:.6f} {(y2 - y1) / H:.6f}")
            if lines:
                p = ylab / (rel.rsplit(".", 1)[0] + ".txt"); p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with open(out / "物理复核清单.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f); w.writerow(["图像", "层级", "原因", "框坐标", "备注"]); w.writerows(recheck)

    # 一致性（只统计两人都审过的图）
    rep = [f"复核人：{', '.join(names)}", f"有结论的图：{len(final)} 张；真缺陷框 {ndef} 个",
           f"预筛无框、未人工复核：{len(unseen)} 张（见 预筛无框_未人工复核清单.txt）",
           f"预筛无框的抽检图：已审 {len(spot)} 张，其中判有真缺陷 {spot_def} 张"
           + (f"（漏检率约 {spot_def / len(spot):.1%}）" if spot else ""), ""]
    if len(names) >= 2:
        A, B = names[0], names[1]
        both = [r for r in all_rel if revs[A].get(r, {}).get("verdict") and revs[B].get(r, {}).get("verdict")]
        k, n, po = kappa([(revs[A][r]["verdict"], revs[B][r]["verdict"]) for r in both])
        rep.append(f"片级结论：两人都审 {n} 张，一致率 {po:.1%}，Cohen's κ = {_kfmt(k)}" if n else "片级结论：还没有两人都审过的图")
        bp = []
        for r in both:
            la = {b["id"]: b.get("label") for b in revs[A][r].get("boxes", []) if b.get("src") != "manual"}
            lb = {b["id"]: b.get("label") for b in revs[B][r].get("boxes", []) if b.get("src") != "manual"}
            bp += [(la[i], lb[i]) for i in set(la) & set(lb)]
        k2, n2, po2 = kappa(bp)
        if n2:
            rep.append(f"框级结论（真值/模型/候选框，按同一框编号配对）：{n2} 个，一致率 {po2:.1%}，Cohen's κ = {_kfmt(k2)}")
            conf = Counter((E.BOX_LABEL_CN.get(x, x), E.BOX_LABEL_CN.get(y, y)) for x, y in bp if x and y and x != y)
            if conf:
                rep.append("  最常见的分歧（A 判 → B 判）：")
                rep += [f"    {x} → {y}：{c}" for (x, y), c in conf.most_common(8)]
        rep.append("  参考：κ > 0.8 很好；0.6–0.8 可用；< 0.6 说明规范需要再讲清楚")
    rep.append("")
    by_role = defaultdict(Counter)
    for r in all_rel:
        role = next((revs[n][r].get("role", "") for n in names if r in revs[n]), "") or "未登记"
        by_role[role][final.get(r, "未审")] += 1
    rep.append("按用途统计（最终结论）：")
    for role, c in sorted(by_role.items()):
        tot = sum(v for k, v in c.items() if k != "未审")
        dr = c["defect"] / tot if tot else 0
        rep.append(f"  {role}：已定 {tot} 张，合格 {c['clean']}，有缺陷 {c['defect']}（{dr:.1%}），"
                   f"需复核 {c['recheck']}，图像异常 {c['bad_image']}，分歧 {c['disagree']}")
    (out / "一致性报告.txt").write_text("\n".join(rep) + "\n", encoding="utf-8")
    print("\n".join(rep)); print("输出目录：", out)


if __name__ == "__main__":
    main()
