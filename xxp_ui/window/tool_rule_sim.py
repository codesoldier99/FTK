# -*- coding: utf-8 -*-
"""判定规则试算器（2026-12-10）：改分区阈值 / 最低置信度，用历史检测明细重新判一遍，看合格率怎么变、哪些片会翻转。

    python -m window.tool_rule_sim [--root 结果目录]

判定用的就是检测程序里的 check_defect_in_region（传入改过的阈值表），所以默认阈值重判应与当时结论一致；
窗口里显示这个“自检一致率”。试算不改任何检测参数；满意后导出阈值表，交给工艺 / 开发确认后再改程序。
"""
from __future__ import annotations

import copy
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (QAbstractItemView, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                             QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QScrollArea, QSpinBox,
                             QSplitter, QVBoxLayout, QWidget)

from window import theme as T
from window import tool_common as C

# 界面上的阈值项：(分区, 键, 中文, 是否整数)
FIELDS = [
    ("A", "splash_um", "A 区点子上限 μm", False), ("A", "scratch_width_um", "A 区划痕宽度上限 μm", False),
    ("A", "scratch_length_um", "A 区划痕长度上限 μm", False), ("A", "scratch_count", "A 区划痕条数（达到即 NG）", True),
    ("B", "splash_min_um", "B 区点子计数下限 μm", False), ("B", "splash_max_um", "B 区点子上限 μm", False),
    ("B", "splash_count", "B 区点子个数上限", True), ("B", "scratch_um", "B 区划痕长度上限 μm", False),
    ("B", "scratch_total_um", "B 区划痕总长上限 μm", False),
    ("C", "splash_max_um", "C 区点子上限 μm", False), ("C", "scratch_um", "C 区划痕长度上限 μm", False),
    ("D", "chipping_um", "D 区崩边上限 μm", False),
]


def _judge_mod():
    import image_processor_updown as IPU      # 检测程序本身（第一次导入要几秒）
    return IPU


def rejudge_surface(rec: dict, rules: dict, min_conf: float, check) -> Tuple[int, List[str]]:
    """按 rules 重判一面。返回 (结论, NG 理由)。与检测程序 process_image_with_sahi + 结论汇总的逻辑一致。"""
    reasons = []
    for r in rec.get("reasons", []):                     # 拟圆失败 / 视场切边 / 模型未加载：与框无关，保留
        if "外圆拟合失败" in r or "视场切边" in r or r in ("circle_fit_failed", "model_not_loaded"):
            reasons.append(r)
    circle = rec.get("circle")
    dets = [d for d in rec.get("defects", []) if float(d.get("confidence", 1.0)) >= min_conf]
    if circle:
        alld = [{"type": d["category"], "size": (d["bbox"]["width"], d["bbox"]["height"]),
                 "region_ratio": d.get("region_ratio", -1)} for d in dets]
        for d, info in zip(dets, alld):
            ok, why = check(info["type"], info["size"], info, alld, info["region_ratio"], circle["radius"], rules=rules)
            if not ok and why != "ignore":
                reasons.append(why)
    return (0 if reasons else 1), reasons


class RuleSim(C.ToolWindow):
    def __init__(self, root: Optional[str] = None, parent=None):
        super().__init__("判定规则试算器", "改一改分区阈值或最低置信度，用历史检测明细重新判一遍：合格率会变多少、哪些片会从 OK 变 NG 或反过来。"
                         "只是试算，不改检测程序；用默认阈值重判时应与当时结论一致（见“自检一致率”）。", parent=parent)
        self.IPU = None
        self.data: List[Tuple[C.Tray, Dict[int, Dict[int, dict]]]] = []
        self.changes = []
        split = QSplitter(Qt.Horizontal)
        # 左：选盘
        lw = QWidget(); lv = QVBoxLayout(lw); lv.setContentsMargins(0, 0, 0, 0)
        r = QHBoxLayout()
        self.ed_root = QLineEdit(str(root or C.remember("rulesim/root", default=str(C.default_results_root()))))
        r.addWidget(self.ed_root, 1)
        r.addWidget(C.button("选择…", self._pick_root, "folder-open"))
        r.addWidget(C.button("刷新", self.scan, "refresh"))
        lv.addLayout(r)
        lv.addWidget(QLabel("选择要试算的盘（可多选，只列出有检测明细的盘）："))
        self.lst = QListWidget(); self.lst.setSelectionMode(QAbstractItemView.ExtendedSelection)
        lv.addWidget(self.lst, 1)
        split.addWidget(lw)
        # 中：阈值
        gw = QWidget(); gv = QVBoxLayout(gw); gv.setContentsMargins(0, 0, 0, 0)
        box = QGroupBox("阈值（默认值 = 当前检测程序）")
        form = QFormLayout(box)
        self.spins = {}
        for zone, key, cn, is_int in FIELDS:
            sp = QSpinBox() if is_int else QDoubleSpinBox()
            if is_int:
                sp.setRange(1, 99)
            else:
                sp.setRange(0.0, 5000.0); sp.setDecimals(1); sp.setSingleStep(5.0)
            sp.valueChanged.connect(self._mark_changed)
            form.addRow(cn, sp)
            self.spins[(zone, key)] = sp
        self.sp_conf = QDoubleSpinBox(); self.sp_conf.setRange(0.25, 0.99); self.sp_conf.setSingleStep(0.05); self.sp_conf.setDecimals(2)
        self.sp_conf.setToolTip("低于此置信度的框不参与判定。检测时只保存了 ≥0.25 的框，所以不能低于 0.25。")
        self.sp_conf.valueChanged.connect(self._mark_changed)
        form.addRow("最低置信度", self.sp_conf)
        gv.addWidget(box)
        h = QHBoxLayout()
        h.addWidget(C.button("恢复默认", self.reset))
        h.addWidget(C.button("导出阈值表…", self.export_rules, "file-export"))
        gv.addLayout(h)
        self.btn_run = C.button("试算", self.run, "player-play", primary=True)
        gv.addWidget(self.btn_run)
        gv.addStretch(1)
        sc = QScrollArea(); sc.setWidget(gw); sc.setWidgetResizable(True); sc.setMinimumWidth(330)
        split.addWidget(sc)
        # 右：结果
        rw = QWidget(); rv = QVBoxLayout(rw); rv.setContentsMargins(0, 0, 0, 0)
        self.lb_sum = QLabel("—"); self.lb_sum.setWordWrap(True)
        self.lb_sum.setStyleSheet(f"font-size: 11pt; color: {T.TEXT};")
        rv.addWidget(self.lb_sum)
        self.tbl = C.new_table()
        self.tbl.itemSelectionChanged.connect(self._preview)
        rv.addWidget(self.tbl, 2)
        self.img = QLabel(); self.img.setAlignment(Qt.AlignCenter); self.img.setMinimumHeight(220)
        self.img.setStyleSheet(f"background: {T.BG}; border: 1px solid {T.BORDER};")
        rv.addWidget(self.img, 2)
        h2 = QHBoxLayout(); h2.addStretch(1); h2.addWidget(C.button("导出翻转清单…", self.export_changes, "file-export"))
        rv.addLayout(h2)
        split.addWidget(rw)
        split.setSizes([300, 340, 640])
        self.body.addWidget(split, 1)
        self.reset()
        self.scan()

    # ---------------------------------------------------------- 阈值
    def defaults(self) -> dict:
        try:
            if self.IPU is None:
                self.say("正在载入检测程序的判定规则…")
                self.IPU = _judge_mod()
            return copy.deepcopy(self.IPU.DEFAULT_RULES)
        except Exception as e:  # noqa: BLE001
            self.say(f"载入检测程序失败：{e}", "err")
            raise

    def reset(self):
        d = self.defaults()
        for (zone, key), sp in self.spins.items():
            sp.blockSignals(True); sp.setValue(d[zone][key]); sp.blockSignals(False)
        self.sp_conf.blockSignals(True); self.sp_conf.setValue(0.25); self.sp_conf.blockSignals(False)
        self._mark_changed()

    def rules(self) -> dict:
        r = self.defaults()
        for (zone, key), sp in self.spins.items():
            r[zone][key] = int(sp.value()) if isinstance(sp, QSpinBox) else float(sp.value())
        return r

    def _mark_changed(self):
        d = self.defaults()
        for (zone, key), sp in self.spins.items():
            ch = abs(float(sp.value()) - float(d[zone][key])) > 1e-9
            sp.setStyleSheet(f"background: {T.PRIMARY_SOFT}; font-weight: bold;" if ch else "")
        self.sp_conf.setStyleSheet(f"background: {T.PRIMARY_SOFT}; font-weight: bold;" if self.sp_conf.value() > 0.25 else "")

    # ---------------------------------------------------------- 数据
    def _pick_root(self):
        d = C.ask_dir(self, "选择检测结果目录", "rulesim/root", Path(self.ed_root.text()))
        if d:
            self.ed_root.setText(str(d))
            self.scan()

    def scan(self):
        root = Path(self.ed_root.text())
        C.remember("rulesim/root", str(root))
        self.lst.clear()
        self.trays = [t for t in C.find_trays(root) if t.has_details]
        for t in reversed(self.trays):
            it = QListWidgetItem(t.label)
            it.setData(Qt.UserRole, str(t.path))
            self.lst.addItem(it)
        if self.lst.count():
            self.lst.item(0).setSelected(True)
        self.say(f"找到 {len(self.trays)} 盘有检测明细。" if self.trays else
                 "这个目录下没有检测明细（2026-12-10 之后检测的盘才有）。", "info" if self.trays else "warn")

    def run(self):
        sel = [Path(i.data(Qt.UserRole)) for i in self.lst.selectedItems()]
        if not sel:
            QMessageBox.information(self, "试算", "先在左边选至少一盘。")
            return
        rules, conf = self.rules(), float(self.sp_conf.value())
        base = self.defaults()
        check = self.IPU.check_defect_in_region
        self.say("试算中…")
        n = same_default = ok0 = ok1 = 0
        self.changes = []
        for tp in sel:
            det = C.load_details(tp)
            for pos, surfs in sorted(det.items()):
                if 1 not in surfs or 2 not in surfs:
                    continue
                n += 1
                orig = C.piece_verdict(surfs)
                d_def = [rejudge_surface(surfs[k], base, 0.25, check)[0] for k in (1, 2)]
                if (1 if all(d_def) else 0) == orig:
                    same_default += 1
                new = [rejudge_surface(surfs[k], rules, conf, check) for k in (1, 2)]
                nv = 1 if new[0][0] and new[1][0] else 0
                ok0 += orig
                ok1 += nv
                if nv != orig:
                    why = "；".join(new[0][1] + new[1][1])[:200] if nv == 0 else "；".join(
                        x for k in (1, 2) for x in surfs[k].get("reasons", []))[:200]
                    self.changes.append((tp, pos, orig, nv, why))
        if not n:
            self.say("选中的盘里没有完整（两面）的检测明细。", "warn")
            return
        flip_ng = sum(1 for c in self.changes if c[3] == 0)
        flip_ok = len(self.changes) - flip_ng
        col = T.SUCCESS if ok1 >= ok0 else T.DANGER
        self.lb_sum.setText(
            f"共 {n} 片（{len(sel)} 盘）。合格率：当时 <b>{ok0 / n * 100:.1f}%</b> → 试算 "
            f"<b style='color:{col}'>{ok1 / n * 100:.1f}%</b>（{(ok1 - ok0) / n * 100:+.1f} 个百分点）。<br>"
            f"OK→NG <b>{flip_ng}</b> 片，NG→OK <b>{flip_ok}</b> 片。"
            f"<span style='color:{T.TEXT_MUTED}'>　自检一致率（默认阈值重判 = 当时结论）：{same_default}/{n}</span>")
        C.fill_table(self.tbl, ["盘", "孔位", "当时", "试算", "原因（试算 NG 的理由 / 当时 NG 的理由）"],
                     [(Path(c[0]).name, c[1], "OK" if c[2] else "NG", "OK" if c[3] else "NG", c[4]) for c in self.changes],
                     colors=[T.DANGER if c[3] == 0 else T.SUCCESS for c in self.changes])
        warn = same_default < n
        self.say("试算完成。点表格里的一行看结果图。" + (
            f"　注意：有 {n - same_default} 片默认阈值重判与当时结论不同（可能当时开了二阶段复判 / 划痕校验，"
            f"或检测程序版本不同），这些片的试算结果仅供参考。" if warn else ""), "warn" if warn else "ok")

    def _preview(self):
        rows = {i.row() for i in self.tbl.selectedItems()}
        if not rows:
            return
        tp, pos, *_ = self.changes[min(rows)]
        for s in (1, 2):
            p = C.result_image(tp, pos, s)
            if p:
                pm = QPixmap(str(p))
                if not pm.isNull():
                    self.img.setPixmap(pm.scaled(self.img.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
                    self.img.setToolTip(str(p))
                    return
        self.img.setText("没有找到结果图")

    def export_rules(self):
        f = C.ask_save(self, "导出阈值表", "rulesim/export", f"判定阈值_{time.strftime('%Y%m%d_%H%M')}.json", "JSON (*.json)")
        if not f:
            return
        d, r = self.defaults(), self.rules()
        diff = {f"{z}.{k}": {"当前": d[z][k], "试算": r[z][k]} for (z, k) in self.spins if d[z][k] != r[z][k]}
        f.write_text(json.dumps({"说明": "判定规则试算器导出；“试算”列是建议值。改检测程序请修改 image_processor_updown.DEFAULT_RULES。",
                                 "最低置信度": self.sp_conf.value(), "改动": diff, "完整阈值表": r},
                                ensure_ascii=False, indent=2), encoding="utf-8")
        self.say(f"已导出 {f}", "ok")

    def export_changes(self):
        if not self.changes:
            QMessageBox.information(self, "导出", "没有翻转的片（或还没试算）。")
            return
        f = C.ask_save(self, "导出翻转清单", "rulesim/export", f"规则试算翻转清单_{time.strftime('%Y%m%d_%H%M')}.csv")
        if f:
            C.write_csv(f, ["盘目录", "孔位", "当时", "试算", "原因"],
                        [(str(c[0]), c[1], "OK" if c[2] else "NG", "OK" if c[3] else "NG", c[4]) for c in self.changes])
            self.say(f"已导出 {f}", "ok")


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--root")
    a, _ = ap.parse_known_args()
    C.run_tool(lambda: RuleSim(a.root))


if __name__ == "__main__":
    main()
