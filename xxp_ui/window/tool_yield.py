# -*- coding: utf-8 -*-
"""良率报表（2026-12-10）：按时间段 / 料号统计良率，缺陷帕累托，144 孔位不良率热图，逐盘明细；可导出。

    python -m window.tool_yield [--root 结果目录]

数据来源二选一：结果文件夹（检测明细，含分区）或数据库（含更早的历史，只有类别）。
"""
from __future__ import annotations

import html
import sys
import time
from pathlib import Path
from typing import List, Optional

from PyQt5.QtCore import QDate, Qt
from PyQt5.QtWidgets import (QComboBox, QDateEdit, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                             QRadioButton, QTabWidget, QVBoxLayout, QWidget)

from window import report_data as D
from window import theme as T
from window import tool_common as C


class YieldReport(C.ToolWindow):
    def __init__(self, root: Optional[str] = None, parent=None):
        super().__init__("良率报表", "按时间段和料号统计合格率；看主要是什么缺陷（帕累托）、哪些孔位老出问题（热图）。"
                         "数据来自每盘的检测明细（含分区），或数据库（含更早的历史，但只有缺陷类别）。", parent=parent)
        self.pieces: List[D.Piece] = []
        top = QHBoxLayout()
        self.rb_dir = QRadioButton("结果文件夹")
        self.rb_db = QRadioButton("数据库")
        self.rb_dir.setChecked(True)
        top.addWidget(QLabel("数据来源："))
        top.addWidget(self.rb_dir)
        self.ed_root = QLineEdit(str(root or C.remember("yield/root", default=str(C.default_results_root()))))
        top.addWidget(self.ed_root, 1)
        top.addWidget(C.button("选择…", self._pick_root, "folder-open"))
        top.addWidget(self.rb_db)
        self.body.addLayout(top)

        flt = QHBoxLayout()
        flt.addWidget(QLabel("从"))
        self.d0 = QDateEdit(QDate.currentDate().addDays(-30)); self.d0.setCalendarPopup(True); self.d0.setDisplayFormat("yyyy-MM-dd")
        self.d1 = QDateEdit(QDate.currentDate()); self.d1.setCalendarPopup(True); self.d1.setDisplayFormat("yyyy-MM-dd")
        flt.addWidget(self.d0); flt.addWidget(QLabel("到")); flt.addWidget(self.d1)
        flt.addWidget(QLabel("料号"))
        self.cb_part = QComboBox(); self.cb_part.addItem("全部"); self.cb_part.setMinimumWidth(140)
        flt.addWidget(self.cb_part)
        self.cb_zone = QComboBox(); self.cb_zone.addItems(["帕累托按 类别·分区", "帕累托只按类别"])
        flt.addWidget(self.cb_zone)
        flt.addStretch(1)
        self.btn_run = C.button("统计", self.run, "chart-bar", primary=True)
        flt.addWidget(self.btn_run)
        flt.addWidget(C.button("导出报表…", self.export, "file-export"))
        self.body.addLayout(flt)

        # KPI
        kp = QHBoxLayout()
        self.kpi = {}
        for k, t in (("trays", "盘数"), ("pieces", "检测片数"), ("ok", "合格"), ("ng", "不合格"), ("yield", "合格率")):
            f, v = C.card()
            a = QLabel("—"); a.setStyleSheet(f"font-size: 20pt; font-weight: bold; color: {T.PRIMARY_DARK}; border: none;")
            b = QLabel(t); b.setStyleSheet(f"color: {T.TEXT_MUTED}; border: none;")
            v.addWidget(a); v.addWidget(b)
            self.kpi[k] = a
            kp.addWidget(f)
        self.body.addLayout(kp)

        self.tabs = QTabWidget()
        self.cv_day, self.fig_day = C.mpl_canvas()
        self.cv_par, self.fig_par = C.mpl_canvas()
        self.cv_hole, self.fig_hole = C.mpl_canvas(6, 5)
        self.tbl_par = C.new_table()
        self.tbl_tray = C.new_table()
        w = QWidget(); g = QHBoxLayout(w); g.addWidget(self.cv_par, 3); g.addWidget(self.tbl_par, 2)
        self.tabs.addTab(self.cv_day, "每日合格率")
        self.tabs.addTab(w, "缺陷帕累托")
        self.tabs.addTab(self.cv_hole, "孔位不良率热图")
        self.tabs.addTab(self.tbl_tray, "逐盘明细")
        self.body.addWidget(self.tabs, 1)
        self.say("选好数据来源和时间段，点“统计”。")

    def _pick_root(self):
        d = C.ask_dir(self, "选择检测结果目录", "yield/root", Path(self.ed_root.text()))
        if d:
            self.ed_root.setText(str(d))
            self.rb_dir.setChecked(True)

    def _range(self):
        t0 = time.mktime(self.d0.date().toPyDate().timetuple())
        t1 = time.mktime(self.d1.date().addDays(1).toPyDate().timetuple())
        return t0, t1

    def load(self) -> List[D.Piece]:
        t0, t1 = self._range()
        if self.rb_db.isChecked():
            return D.pieces_from_db(t0, t1)
        root = Path(self.ed_root.text())
        C.remember("yield/root", str(root))
        trays = [t for t in C.find_trays(root) if t0 <= t.stamp < t1]
        no_det = sum(1 for t in trays if not t.has_details)
        ps = D.pieces_from_folders(trays)
        if no_det:
            self._note = f"（{no_det} 盘没有检测明细（2026-12-10 之前的结果），未计入；更早的历史请用“数据库”来源）"
        return ps

    def run(self):
        self._note = ""
        self.say("统计中…")
        try:
            ps = self.load()
        except Exception as e:  # noqa: BLE001
            self.say(f"读取失败：{e}", "err")
            return
        parts = sorted({p.part_no for p in ps if p.part_no})
        cur = self.cb_part.currentText()
        self.cb_part.blockSignals(True)
        self.cb_part.clear(); self.cb_part.addItem("全部"); self.cb_part.addItems(parts)
        if cur in parts:
            self.cb_part.setCurrentText(cur)
        self.cb_part.blockSignals(False)
        if self.cb_part.currentText() != "全部":
            ps = [p for p in ps if p.part_no == self.cb_part.currentText()]
        self.pieces = ps
        self.draw()
        s = D.summary(ps)
        self.say(f"共 {s['trays']} 盘、{s['pieces']} 片。{self._note}", "ok" if ps else "warn")

    def draw(self):
        ps = self.pieces
        s = D.summary(ps)
        for k, lb in self.kpi.items():
            v = s[k]
            lb.setText("—" if v is None else (f"{v * 100:.1f}%" if k == "yield" else str(v)))
        # 每日
        f = self.fig_day; f.clear(); ax = f.add_subplot(111)
        days = D.by_day(ps)
        if days:
            xs = [d[0][5:] for d in days]
            ax.bar(xs, [d[1] for d in days], color="#CBD5E1", label="检测片数")
            ax.set_ylabel("片数")
            ax2 = ax.twinx()
            ax2.plot(xs, [d[3] * 100 for d in days], color=T.PRIMARY, marker="o", label="合格率")
            ax2.set_ylabel("合格率 %"); ax2.set_ylim(0, 100)
            for x, d in zip(xs, days):
                ax2.annotate(f"{d[3] * 100:.0f}%", (x, d[3] * 100), textcoords="offset points", xytext=(0, 6),
                             ha="center", fontsize=8, color=T.PRIMARY_DARK)
            ax.tick_params(axis="x", rotation=45 if len(xs) > 8 else 0)
            ax.set_title("每日检测量与合格率")
        else:
            ax.text(0.5, 0.5, "没有数据", ha="center", va="center", transform=ax.transAxes)
        self.cv_day.draw()
        # 帕累托
        par = D.pareto(ps, with_zone=self.cb_zone.currentIndex() == 0)
        f = self.fig_par; f.clear(); ax = f.add_subplot(111)
        if par:
            top = par[:12]
            xs = [p[0] for p in top]
            ax.bar(xs, [p[1] for p in top], color=T.DANGER, alpha=0.8)
            ax.set_ylabel("不合格片数")
            ax.tick_params(axis="x", rotation=40)
            for lab in ax.get_xticklabels():
                lab.set_ha("right")
            ax2 = ax.twinx()
            ax2.plot(xs, [p[2] * 100 for p in top], color=T.PRIMARY, marker="o")
            ax2.set_ylim(0, 105); ax2.set_ylabel("累计占比 %")
            ax2.axhline(80, color=T.WARNING, ls="--", lw=1)
            ax.set_title("不合格原因帕累托（一片同一原因只计一次）")
        else:
            ax.text(0.5, 0.5, "没有不合格片", ha="center", va="center", transform=ax.transAxes)
        self.cv_par.draw()
        C.fill_table(self.tbl_par, ["原因", "片数", "累计占比"], [(a, b, f"{c * 100:.1f}%") for a, b, c in par])
        # 热图
        self.draw_holes()
        # 逐盘
        rows = D.by_tray(ps)
        C.fill_table(self.tbl_tray, ["时间", "盘号", "料号", "片数", "合格", "不合格", "合格率", "主要原因", "位置"],
                     [(time.strftime("%Y-%m-%d %H:%M", time.localtime(r["stamp"])), r["tray_id"], r["part_no"], r["pieces"],
                       r["ok"], r["ng"], f"{r['yield'] * 100:.1f}%" if r["yield"] is not None else "", r["top"], r["key"])
                      for r in rows])

    def draw_holes(self):
        import numpy as np
        st = D.hole_stats(self.pieces)
        grid = C.hole_grid()
        rate = np.full((12, 12), np.nan)
        for pos, (n, ng) in st.items():
            if pos in grid and n:
                r, c = grid[pos]
                rate[r, c] = ng / n
        f = self.fig_hole; f.clear(); ax = f.add_subplot(111)
        im = ax.imshow(rate * 100, cmap="Reds", vmin=0, vmax=100)
        for pos, (r, c) in grid.items():
            n, ng = st.get(pos, (0, 0))
            txt = f"{pos}\n{ng}/{n}" if n else f"{pos}"
            v = rate[r, c]
            ax.text(c, r, txt, ha="center", va="center", fontsize=6.5,
                    color="white" if (v == v and v > 0.6) else T.TEXT)
        ax.axvline(5.5, color="white", lw=4)
        ax.set_xticks([]); ax.set_yticks([])
        ax.set_title("孔位不良率（格内：孔位号 / 不合格次数 / 检测次数）")
        f.colorbar(im, ax=ax, fraction=0.04, label="不良率 %")
        self.cv_hole.draw()

    def export(self):
        if not self.pieces:
            QMessageBox.information(self, "导出", "先点“统计”。")
            return
        d = C.ask_dir(self, "选择导出到哪个文件夹", "yield/export", Path.home() / "Desktop")
        if not d:
            return
        out = d / f"良率报表_{time.strftime('%Y%m%d_%H%M%S')}"
        out.mkdir(parents=True, exist_ok=True)
        rows = D.by_tray(self.pieces)
        C.write_csv(out / "逐盘明细.csv", ["时间", "盘号", "料号", "片数", "合格", "不合格", "合格率", "主要原因", "位置"],
                    [(time.strftime("%Y-%m-%d %H:%M", time.localtime(r["stamp"])), r["tray_id"], r["part_no"], r["pieces"],
                      r["ok"], r["ng"], f"{r['yield']:.4f}" if r["yield"] is not None else "", r["top"], r["key"]) for r in rows])
        C.write_csv(out / "每日合格率.csv", ["日期", "片数", "不合格", "合格率"],
                    [(a, b, c, f"{e:.4f}") for a, b, c, e in D.by_day(self.pieces)])
        par = D.pareto(self.pieces, with_zone=self.cb_zone.currentIndex() == 0)
        C.write_csv(out / "缺陷帕累托.csv", ["原因", "片数", "累计占比"], [(a, b, f"{c:.4f}") for a, b, c in par])
        st = D.hole_stats(self.pieces)
        C.write_csv(out / "孔位不良率.csv", ["孔位", "检测次数", "不合格次数", "不良率"],
                    [(p, n, ng, f"{ng / n:.4f}" if n else "") for p, (n, ng) in sorted(st.items())])
        C.write_csv(out / "逐片.csv", ["盘", "盘号", "孔位", "结论", "原因", "料号"],
                    [(p.tray_key, p.tray_id, p.pos, "OK" if p.verdict else "NG",
                      "；".join(f"{C.TYPE_CN.get(a, a)}·{b}" for a, b in sorted(set(p.reasons))), p.part_no) for p in self.pieces])
        for name, fig in (("每日合格率", self.fig_day), ("缺陷帕累托", self.fig_par), ("孔位热图", self.fig_hole)):
            fig.savefig(out / f"{name}.png", dpi=150)
        s = D.summary(self.pieces)
        t0, t1 = self.d0.date().toString("yyyy-MM-dd"), self.d1.date().toString("yyyy-MM-dd")
        (out / "报表.html").write_text(
            f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>良率报表</title>
<style>body{{font-family:"Microsoft YaHei",sans-serif;max-width:980px;margin:24px auto;color:#1F2937}}
h1{{color:#0A5F67}} table{{border-collapse:collapse}} td,th{{border:1px solid #D5DBE1;padding:4px 10px}} img{{max-width:100%}}</style></head><body>
<h1>良率报表</h1><p>时间段 {t0} ～ {t1}　料号：{html.escape(self.cb_part.currentText())}　生成于 {time.strftime('%Y-%m-%d %H:%M')}</p>
<table><tr><th>盘数</th><th>检测片数</th><th>合格</th><th>不合格</th><th>合格率</th></tr>
<tr><td>{s['trays']}</td><td>{s['pieces']}</td><td>{s['ok']}</td><td>{s['ng']}</td><td>{(s['yield'] or 0) * 100:.1f}%</td></tr></table>
<h2>每日合格率</h2><img src="每日合格率.png"><h2>缺陷帕累托</h2><img src="缺陷帕累托.png"><h2>孔位不良率</h2><img src="孔位热图.png">
<p>明细表：逐盘明细.csv、逐片.csv、缺陷帕累托.csv、孔位不良率.csv（Excel 可直接打开）。</p></body></html>""", encoding="utf-8")
        self.say(f"已导出到 {out}", "ok")
        C.open_path(out)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--root")
    a, _ = ap.parse_known_args()
    C.run_tool(lambda: YieldReport(a.root))


if __name__ == "__main__":
    main()
