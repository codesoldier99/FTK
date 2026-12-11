# -*- coding: utf-8 -*-
"""相机质量趋势（2026-12-10）：把每盘的“相机质量/汇总.json”连成曲线，提前发现相机松动、视场偏移、切边变多。

    python -m window.tool_camqc_trend [--root 结果目录]

每盘检测结束时检测程序都会写相机质量汇总（Algorithm/camera_quality.py）：焦后 / 焦前相机视场相对焦面的偏移、
缩放、旋转，各相机切边片数，整盘偏移等。这里按时间排起来，并按规则给出提醒。
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import List, Optional

from PyQt5.QtCore import QDate
from PyQt5.QtWidgets import QDateEdit, QHBoxLayout, QLabel, QLineEdit, QTabWidget

from window import report_data as D
from window import theme as T
from window import tool_common as C


def align_tol() -> float:
    try:
        from window.align_tool import default_tol
        return float(default_tol())
    except Exception:
        return 20.0


def alerts(rows: List[dict], tol: float) -> List[str]:
    """按时间排好的汇总行 → 提醒文字（最新一盘对比前面几盘）。"""
    out = []
    if not rows:
        return out
    last = rows[-1]
    prev = rows[-6:-1]
    for cam, cn in (("back", "焦后"), ("front", "焦前")):
        fv = (last.get("fov") or {}).get(cam) or {}
        dist = fv.get("dist")
        if dist is not None and dist > tol:
            out.append(f"{cn}相机视场中心偏焦面 {dist:.0f} px，超过容许 {tol:.0f} px：用“相机对中助手”调整后重新配准标定。")
        if prev and dist is not None:
            ref = [((r.get("fov") or {}).get(cam) or {}) for r in prev]
            ref = [x for x in ref if x.get("dx") is not None]
            if ref:
                mdx = sorted(x["dx"] for x in ref)[len(ref) // 2]
                mdy = sorted(x["dy"] for x in ref)[len(ref) // 2]
                jump = ((fv["dx"] - mdx) ** 2 + (fv["dy"] - mdy) ** 2) ** 0.5
                if jump > 10:
                    out.append(f"{cn}相机视场比前几盘移动了 {jump:.0f} px：相机或转接口可能松动。")
                mrot = sorted(x.get("rot_deg", 0) for x in ref)[len(ref) // 2]
                if abs(fv.get("rot_deg", mrot) - mrot) > 0.5:
                    out.append(f"{cn}相机旋转比前几盘变化 {fv.get('rot_deg', 0) - mrot:+.2f}°。")
        sc = fv.get("scale")
        if sc is not None and abs(sc - 1) > 0.01:
            out.append(f"{cn}相机缩放 {sc:.3f}（偏离 1 超过 1%）：检查焦距 / 工作距离。")
    n = last.get("n") or 0
    if n:
        for cam, cn in (("back", "焦后"), ("focus", "焦面"), ("front", "焦前")):
            c = last.get(f"cut_{cam}") or 0
            if c / n > 0.5:
                out.append(f"最新一盘{cn}相机有 {c}/{n} 片切边：片子不在画面中央，先做拍摄位置补偿，整盘同方向偏时检查托盘定位。")
        lv = last.get("levels") or {}
        if lv.get("失败"):
            out.append(f"最新一盘有 {lv['失败']} 片相机质量判“失败”（出图异常 / 测不出），请查看逐位置.csv。")
    return out


class CamQcTrend(C.ToolWindow):
    def __init__(self, root: Optional[str] = None, parent=None):
        super().__init__("相机质量趋势", "每盘检测完都会记录相机质量（视场偏移、缩放、旋转、切边片数）。这里按时间画成曲线，"
                         "相机松动、视场慢慢偏移、切边变多都能提前看出来。", parent=parent)
        top = QHBoxLayout()
        self.ed_root = QLineEdit(str(root or C.remember("camqc/root", default=str(C.default_results_root()))))
        top.addWidget(QLabel("结果目录")); top.addWidget(self.ed_root, 1)
        top.addWidget(C.button("选择…", self._pick, "folder-open"))
        top.addWidget(QLabel("从"))
        self.d0 = QDateEdit(QDate.currentDate().addDays(-60)); self.d0.setCalendarPopup(True); self.d0.setDisplayFormat("yyyy-MM-dd")
        self.d1 = QDateEdit(QDate.currentDate()); self.d1.setCalendarPopup(True); self.d1.setDisplayFormat("yyyy-MM-dd")
        top.addWidget(self.d0); top.addWidget(QLabel("到")); top.addWidget(self.d1)
        top.addWidget(C.button("刷新", self.run, "refresh", primary=True))
        top.addWidget(C.button("导出…", self.export, "file-export"))
        self.body.addLayout(top)
        f, v = C.card("提醒")
        self.lb_alert = QLabel("—"); self.lb_alert.setWordWrap(True); self.lb_alert.setStyleSheet("border: none;")
        v.addWidget(self.lb_alert)
        self.body.addWidget(f)
        self.tabs = QTabWidget()
        self.cv1, self.f1 = C.mpl_canvas()
        self.cv2, self.f2 = C.mpl_canvas()
        self.cv3, self.f3 = C.mpl_canvas()
        self.tbl = C.new_table()
        self.tabs.addTab(self.cv1, "视场偏移（相对焦面）")
        self.tabs.addTab(self.cv2, "切边片数")
        self.tabs.addTab(self.cv3, "整盘偏移 / 等级")
        self.tabs.addTab(self.tbl, "逐盘数据")
        self.body.addWidget(self.tabs, 1)
        self.rows: List[dict] = []
        self.run()

    def _pick(self):
        d = C.ask_dir(self, "选择检测结果目录", "camqc/root", Path(self.ed_root.text()))
        if d:
            self.ed_root.setText(str(d)); self.run()

    def run(self):
        root = Path(self.ed_root.text())
        C.remember("camqc/root", str(root))
        t0 = time.mktime(self.d0.date().toPyDate().timetuple())
        t1 = time.mktime(self.d1.date().addDays(1).toPyDate().timetuple())
        trays = [t for t in C.find_trays(root) if t.has_qc and t0 <= t.stamp < t1]
        self.rows = D.qc_series(trays)
        tol = align_tol()
        self.draw(tol)
        al = alerts(self.rows, tol)
        if not self.rows:
            self.lb_alert.setText("这个时间段没有相机质量记录。")
        elif al:
            self.lb_alert.setText("<br>".join(f"<span style='color:{T.DANGER}'>● </span>{a}" for a in al))
        else:
            self.lb_alert.setText(f"<span style='color:{T.SUCCESS}'>● 最新一盘相机质量正常，与前几盘相比没有明显变化。</span>")
        self.say(f"{len(self.rows)} 盘有相机质量记录。")

    def draw(self, tol: float):
        rows = self.rows
        xs = list(range(len(rows)))
        labels = [time.strftime("%m-%d %H:%M", time.localtime(r["_tray"].stamp)) for r in rows]

        def xt(ax):
            step = max(1, len(xs) // 12)
            ax.set_xticks(xs[::step]); ax.set_xticklabels(labels[::step], rotation=35, ha="right", fontsize=8)

        f = self.f1; f.clear(); ax = f.add_subplot(111)
        for cam, cn, col in (("back", "焦后", T.PRIMARY), ("front", "焦前", T.WARNING)):
            ys = [((r.get("fov") or {}).get(cam) or {}).get("dist") for r in rows]
            ax.plot(xs, [y if y is not None else float("nan") for y in ys], marker="o", color=col, label=f"{cn}相机")
        ax.axhline(tol, color=T.DANGER, ls="--", lw=1, label=f"容许 {tol:.0f} px")
        ax.set_ylabel("视场中心偏焦面 px"); ax.legend(); ax.set_title("焦后 / 焦前相机视场中心偏移"); xt(ax)
        self.cv1.draw()
        f = self.f2; f.clear(); ax = f.add_subplot(111)
        for cam, cn, col in (("back", "焦后", T.PRIMARY), ("focus", "焦面", T.SUCCESS), ("front", "焦前", T.WARNING)):
            ax.plot(xs, [r.get(f"cut_{cam}") or 0 for r in rows], marker="o", color=col, label=cn)
        ax.set_ylabel("切边片数（每盘）"); ax.legend(); ax.set_title("各相机切边片数"); xt(ax)
        self.cv2.draw()
        f = self.f3; f.clear()
        ax = f.add_subplot(121)
        ox = [(r.get("offset_px") or [None, None])[0] for r in rows]
        oy = [(r.get("offset_px") or [None, None])[1] for r in rows]
        ax.plot(xs, [v if v is not None else float("nan") for v in ox], marker="o", label="X")
        ax.plot(xs, [v if v is not None else float("nan") for v in oy], marker="o", label="Y")
        ax.set_title("整盘偏移 px（托盘定位 / 拍摄补偿）"); ax.legend(); xt(ax)
        ax = f.add_subplot(122)
        bottom = [0] * len(rows)
        for lv, col in (("通过", T.SUCCESS), ("预警", T.WARNING), ("切边", "#F97316"), ("失败", T.DANGER)):
            vals = [(r.get("levels") or {}).get(lv, 0) for r in rows]
            ax.bar(xs, vals, bottom=bottom, color=col, label=lv)
            bottom = [a + b for a, b in zip(bottom, vals)]
        ax.set_title("每盘相机质量等级"); ax.legend(fontsize=8); xt(ax)
        self.cv3.draw()
        C.fill_table(self.tbl, ["时间", "盘号", "片数", "通过", "预警", "切边", "失败", "焦后偏移px", "焦前偏移px",
                                "焦后缩放", "焦前缩放", "焦后旋转°", "焦前旋转°", "切边(后/面/前)", "整盘偏移", "目录"],
                     [self._row(r) for r in rows])

    @staticmethod
    def _row(r):
        fb = (r.get("fov") or {}).get("back") or {}
        ff = (r.get("fov") or {}).get("front") or {}
        lv = r.get("levels") or {}
        t = r["_tray"]
        off = r.get("offset_px") or ["", ""]
        return (t.time_text, t.tray_id, r.get("n"), lv.get("通过", 0), lv.get("预警", 0), lv.get("切边", 0), lv.get("失败", 0),
                fb.get("dist"), ff.get("dist"), fb.get("scale"), ff.get("scale"), fb.get("rot_deg"), ff.get("rot_deg"),
                f"{r.get('cut_back', '')}/{r.get('cut_focus', '')}/{r.get('cut_front', '')}",
                f"{off[0]}, {off[1]}", str(t.path))

    def export(self):
        if not self.rows:
            return
        f = C.ask_save(self, "导出相机质量趋势", "camqc/export", f"相机质量趋势_{time.strftime('%Y%m%d_%H%M')}.csv")
        if f:
            C.write_csv(f, ["时间", "盘号", "片数", "通过", "预警", "切边", "失败", "焦后偏移px", "焦前偏移px", "焦后缩放",
                            "焦前缩放", "焦后旋转°", "焦前旋转°", "切边(后/面/前)", "整盘偏移", "目录"], [self._row(r) for r in self.rows])
            for name, fig in (("视场偏移", self.f1), ("切边", self.f2), ("整盘偏移", self.f3)):
                fig.savefig(f.with_name(f.stem + f"_{name}.png"), dpi=150)
            self.say(f"已导出 {f}", "ok")


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--root")
    a, _ = ap.parse_known_args()
    C.run_tool(lambda: CamQcTrend(a.root))


if __name__ == "__main__":
    main()
