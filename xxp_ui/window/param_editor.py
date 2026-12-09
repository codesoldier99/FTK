# -*- coding: utf-8 -*-
"""全部参数表界面（参照 Mission Planner 的 Full Parameter List / Full Parameter Tree）。

左边分组树，右边参数表：参数名 | 名称 | 值 | 默认值 | 单位 / 范围 | 来源 | 说明。
* 改值后该行变黄（未保存）；与默认值不同的参数名加粗；“来源 = 外部”的行（启动前由环境变量设置）不能在这里改。
* 保存：只把与默认值不同的参数写进本机参数文件 configs/params.local.yaml（原文件备份为 .bak）。
* 从文件加载 / 另存为 / 与文件比较：在不同机器、不同时间的参数之间搬运和核对（例如公司 → 工厂）。
* 参数在进程启动时读取：保存后需要重启软件才生效（“保存并重启”）。
数据与校验全部在 xxp_platform/params.py，这里只是界面。
"""
from __future__ import annotations

import os
from glob import glob
from pathlib import Path
from typing import Any, Dict, Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QFont
from PyQt5.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QTextEdit, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from xxp_platform import params as P

COLS = ["参数名", "名称", "值", "默认值", "单位 / 范围", "来源", "说明"]
C_KEY, C_LABEL, C_VALUE, C_DEFAULT, C_RANGE, C_SOURCE, C_DESC = range(7)
PENDING_BG = QColor(255, 243, 176)
ERROR_BG = QColor(255, 205, 205)


def _range_text(p: P.Param) -> str:
    if p.choices:
        return " / ".join(v or "（空）" for v, _ in p.choices)
    t = p.unit
    if p.lo is not None or p.hi is not None:
        t = (t + "  " if t else "") + f"{p.lo:g} ~ {p.hi:g}"
    return t


class ParamEditor(QWidget):
    """参数表。restart_requested：用户点了“保存并重启”。"""

    restart_requested = pyqtSignal()
    saved = pyqtSignal(str)

    def __init__(self, parent=None, path: Optional[Path] = None, environ=None, ask=True,
                 keys=None, writer=None, reader=None):
        """keys：只显示这些参数（配方编辑只列产品参数）；writer(values) 替代写本机参数文件
        （配方编辑：写 <料号>.yaml）。两者都给 = 配方模式：不标“配方”来源、不锁配方决定的参数。"""
        super().__init__(parent)
        self._reg = [p for p in P.REGISTRY if keys is None or p.key in set(keys)]
        self._writer = writer
        self._reader = reader                 # 配方模式：读 <料号>.yaml（相对路径展开成程序目录下的绝对路径）
        self._recipe_mode = writer is not None
        self._path = Path(path) if path else P.params_file()
        self._env = os.environ if environ is None else environ
        self._ask = ask                     # 测试时 False：不弹确认框
        self._pending: Dict[str, Any] = {}  # 未保存的修改（已校验的值）
        self._errors: Dict[str, str] = {}
        self._rows: Dict[str, int] = {}
        self._widgets: Dict[str, QWidget] = {}
        self._loading = False
        self._build()
        self.reload()

    # ------------------------------------------------------------------ 界面
    def _build(self):
        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索：参数名 / 名称 / 说明")
        self.search.textChanged.connect(self._filter)
        self.only_changed = QCheckBox("只看改过的")
        self.only_changed.toggled.connect(self._filter)
        bar.addWidget(self.search, 2)
        bar.addWidget(self.only_changed)
        self.btn_reload = QPushButton("刷新")
        self.btn_save = QPushButton("保存")
        self.btn_save_restart = QPushButton("保存并重启")
        self.btn_default = QPushButton("选中恢复默认")
        self.btn_load = QPushButton("从文件加载…")
        self.btn_export = QPushButton("另存为文件…")
        self.btn_compare = QPushButton("与文件比较…")
        for b in (self.btn_reload, self.btn_save, self.btn_save_restart, self.btn_default,
                  self.btn_load, self.btn_export, self.btn_compare):
            bar.addWidget(b)
        self.btn_reload.clicked.connect(lambda: self.reload(confirm=True))
        self.btn_save.clicked.connect(self.save)
        self.btn_save_restart.clicked.connect(self._save_and_restart)
        self.btn_default.clicked.connect(self.reset_selected)
        self.btn_load.clicked.connect(lambda: self.load_from_file())
        self.btn_export.clicked.connect(lambda: self.export_to_file())
        self.btn_compare.clicked.connect(lambda: self.compare_with_file())
        lay.addLayout(bar)

        split = QSplitter(Qt.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["分组"])
        self.tree.itemSelectionChanged.connect(self._filter)
        split.addWidget(self.tree)
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        h = self.table.horizontalHeader()
        for c, mode in ((C_KEY, QHeaderView.ResizeToContents), (C_LABEL, QHeaderView.ResizeToContents),
                        (C_VALUE, QHeaderView.Interactive), (C_DEFAULT, QHeaderView.Interactive),
                        (C_RANGE, QHeaderView.ResizeToContents), (C_SOURCE, QHeaderView.ResizeToContents),
                        (C_DESC, QHeaderView.Stretch)):
            h.setSectionResizeMode(c, mode)
        self.table.setColumnWidth(C_VALUE, 320)
        self.table.setColumnWidth(C_DEFAULT, 160)
        self.table.itemSelectionChanged.connect(self._show_detail)
        split.addWidget(self.table)
        split.setStretchFactor(1, 1)
        split.setSizes([170, 1100])
        lay.addWidget(split, 1)

        self.detail = QTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(90)
        lay.addWidget(self.detail)
        self.status = QLabel()
        lay.addWidget(self.status)

        self.table.setRowCount(len(self._reg))
        for i, p in enumerate(self._reg):
            self._rows[p.key] = i
            for c, text in ((C_KEY, p.key), (C_LABEL, p.label), (C_DEFAULT, P.display(p, p.default)),
                            (C_RANGE, _range_text(p)), (C_DESC, p.desc)):
                it = QTableWidgetItem(text)
                it.setToolTip(text if c == C_DEFAULT and not p.secret else (p.desc or p.label))
                self.table.setItem(i, c, it)
            self.table.setItem(i, C_SOURCE, QTableWidgetItem(""))
            w = self._make_editor(p)
            self._widgets[p.key] = w
            self.table.setCellWidget(i, C_VALUE, w)

        self.tree.clear()
        root = QTreeWidgetItem(["全部"])
        root.setData(0, Qt.UserRole, "")
        self.tree.addTopLevelItem(root)
        for g, name in P.GROUPS:
            n = sum(1 for p in self._reg if p.group == g)
            if not n:
                continue
            it = QTreeWidgetItem([f"{name}（{n}）"])
            it.setData(0, Qt.UserRole, g)
            root.addChild(it)
        root.setExpanded(True)
        self.tree.setCurrentItem(root)

    def _make_editor(self, p: P.Param) -> QWidget:
        if p.kind == "bool":
            w = QComboBox()
            w.addItems(["否", "是"])
            w.currentIndexChanged.connect(lambda _i, k=p.key: self._edited(k))
            return w
        if p.kind == "choice":
            w = QComboBox()
            for v, d in p.choices:
                w.addItem(f"{v or '（空）'}  —  {d}", v)
            w.currentIndexChanged.connect(lambda _i, k=p.key: self._edited(k))
            return w
        if p.kind in ("file", "dir"):
            box = QWidget()
            hl = QHBoxLayout(box)
            hl.setContentsMargins(0, 0, 0, 0)
            cb = QComboBox()
            cb.setEditable(True)
            cb.setInsertPolicy(QComboBox.NoInsert)
            cb.lineEdit().editingFinished.connect(lambda k=p.key: self._edited(k))
            cb.activated.connect(lambda _i, k=p.key: self._edited(k))
            btn = QPushButton("…")
            btn.setFixedWidth(28)
            btn.setToolTip("浏览")
            btn.clicked.connect(lambda _c=False, k=p.key: self._browse(k))
            hl.addWidget(cb, 1)
            hl.addWidget(btn)
            box.combo = cb
            return box
        w = QLineEdit()
        if p.secret:
            w.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        w.editingFinished.connect(lambda k=p.key: self._edited(k))
        return w

    # ------------------------------------------------------------------ 值 <-> 控件
    def _widget_value(self, key: str) -> str:
        p, w = P.BY_KEY[key], self._widgets[key]
        if p.kind == "bool":
            return "1" if w.currentIndex() == 1 else "0"
        if p.kind == "choice":
            return w.currentData() or ""
        if p.kind in ("file", "dir"):
            return w.combo.currentText().strip()
        return w.text().strip()

    def _set_widget(self, key: str, value: Any):
        p, w = P.BY_KEY[key], self._widgets[key]
        if p.kind == "bool":
            w.setCurrentIndex(1 if value else 0)
        elif p.kind == "choice":
            i = w.findData(str(value))
            w.setCurrentIndex(max(i, 0))
        elif p.kind in ("file", "dir"):
            cb = w.combo
            cb.clear()
            for c in self._candidates(p, value):
                cb.addItem(c)
            cb.setEditText("" if value is None else str(value))
        else:
            w.setText(P.to_env(p, value))

    @staticmethod
    def _candidates(p: P.Param, value) -> list:
        """file 参数的下拉候选：当前值 + 默认值，及同目录下符合通配符的文件（如 deploy/weights 下的模型）。"""
        out = []
        for v in (value, p.default):
            if v and str(v) not in out:
                out.append(str(v))
        if p.kind == "file" and p.pattern:
            dirs = {os.path.dirname(str(v)) for v in (value, p.default) if v}
            for d in dirs:
                for pat in p.pattern.split(";"):
                    for f in sorted(glob(os.path.join(d, pat))):
                        if f not in out:
                            out.append(f)
        return out

    def _browse(self, key):
        p = P.BY_KEY[key]
        cur = self._widget_value(key) or str(p.default or "")
        if p.kind == "dir":
            got = QFileDialog.getExistingDirectory(self, p.label, cur)
        else:
            flt = ";;".join([f"{p.label} ({p.pattern.replace(';', ' ')})"] if p.pattern else []) + ";;所有文件 (*)"
            got, _ = QFileDialog.getOpenFileName(self, p.label, os.path.dirname(cur) if cur else "", flt.strip(";"))
        if got:
            self._widgets[key].combo.setEditText(os.path.normpath(got))
            self._edited(key)

    # ------------------------------------------------------------------ 编辑 / 状态
    def _edited(self, key: str):
        if self._loading:
            return
        p = P.BY_KEY[key]
        raw = self._widget_value(key)
        ok, v, msg = P.parse(p, raw)
        base = self._saved.get(key, p.default)
        if not ok:
            self._errors[key] = msg
            self._pending.pop(key, None)
        else:
            self._errors.pop(key, None)
            if P.same(p, v, base):
                self._pending.pop(key, None)
            else:
                self._pending[key] = v
        self._paint_row(key)
        self._update_status()
        if not ok:
            self.detail.setPlainText(msg)

    def _paint_row(self, key: str):
        i = self._rows[key]
        p = P.BY_KEY[key]
        if key in self._errors:
            bg = ERROR_BG
        elif key in self._pending:
            bg = PENDING_BG
        else:
            bg = None
        val = self._pending.get(key, self._saved.get(key, p.default))
        changed = not P.same(p, val, p.default)
        for c in range(len(COLS)):
            it = self.table.item(i, c)
            if it is None:
                continue
            it.setBackground(QBrush(bg) if bg else QBrush())
            if c == C_KEY:
                f = QFont(it.font())
                f.setBold(changed)
                it.setFont(f)
        src = self._source.get(key, "默认")
        if key in self._pending:
            src = "未保存"
        self.table.item(i, C_SOURCE).setText(src)

    def _update_status(self):
        n_err = len(self._errors)
        n = len(self._pending)
        n_chg = sum(1 for k, v in self._saved.items() if not P.same(P.BY_KEY[k], v, P.BY_KEY[k].default))
        t = f"参数文件：{self._path}    与默认值不同：{n_chg} 项    未保存的修改：{n} 项"
        if n_err:
            t += f"    输入有误：{n_err} 项（红色）"
        if self._file_errors:
            t += "    文件问题：" + "；".join(self._file_errors[:3])
        self.status.setText(t)
        self.btn_save.setEnabled(n > 0 and not n_err)
        self.btn_save_restart.setEnabled(not n_err)

    def _show_detail(self):
        rows = {i.row() for i in self.table.selectedIndexes()}
        if len(rows) != 1:
            return
        p = self._reg[rows.pop()]
        lines = [f"{p.key}  {p.label}（{P.GROUP_NAME.get(p.group, p.group)}）",
                 f"默认值：{P.display(p, p.default)}    {_range_text(p)}", p.desc]
        if self._source.get(p.key) == "外部":
            lines.append("⚠ 这个参数在软件启动前已由环境变量设置（启动 bat / 测试），以那里为准；这里修改不生效。")
        if p.key in self._errors:
            lines.append("✗ " + self._errors[p.key])
        lines.append("改动在重启软件后生效。")
        self.detail.setPlainText("\n".join(x for x in lines if x))

    def _filter(self):
        q = self.search.text().strip().lower()
        it = self.tree.currentItem()
        g = it.data(0, Qt.UserRole) if it else ""
        only = self.only_changed.isChecked()
        for p in self._reg:
            i = self._rows[p.key]
            show = (not g or p.group == g)
            if q:
                show = show and (q in p.key.lower() or q in p.label.lower() or q in p.desc.lower())
            if only:
                v = self._pending.get(p.key, self._saved.get(p.key, p.default))
                show = show and (not P.same(p, v, p.default) or p.key in self._pending)
            self.table.setRowHidden(i, not show)

    # ------------------------------------------------------------------ 操作
    def reload(self, confirm=False):
        """从参数文件 + 当前环境重新读。"""
        if confirm and self._pending and self._ask:
            if QMessageBox.question(self, "刷新", f"放弃 {len(self._pending)} 项未保存的修改？") != QMessageBox.Yes:
                return
        rows = [r for r in P.table(self._env, self._path, with_recipe=not self._recipe_mode)
                if r["param"] in self._reg]
        if self._reader is not None:
            file_vals, self._file_errors = self._reader()
            for r in rows:                  # 来源按配方文件算（P.table 读的是未展开的原文）
                p = r["param"]
                if r["source"] != "外部":
                    r["source"] = "文件" if p.key in file_vals and not P.same(p, file_vals[p.key], p.default) else "默认"
        else:
            file_vals, self._file_errors = P.read_file(self._path)
        self._source = {r["param"].key: r["source"] for r in rows}
        # 显示值：外部的显示实际生效值；其余显示“文件里的值（下次启动生效的）”，文件里没有则默认值
        self._saved = {}
        for r in rows:
            p = r["param"]
            if r["source"] == "外部":
                self._saved[p.key] = r["value"]
            else:
                self._saved[p.key] = file_vals.get(p.key, p.default)
        self._running = {r["param"].key: r["value"] for r in rows}
        self._pending.clear()
        self._errors.clear()
        self._loading = True
        try:
            for p in self._reg:
                self._set_widget(p.key, self._saved[p.key])
                locked = self._source[p.key] in ("外部", "配方")
                self._widgets[p.key].setEnabled(not locked)
                if self._source[p.key] == "配方":
                    self._widgets[p.key].setToolTip("由当前料号的配方决定：请到“配方（料号）”页修改")
                self._paint_row(p.key)
        finally:
            self._loading = False
        self._filter()
        self._update_status()

    def pending(self) -> Dict[str, Any]:
        return dict(self._pending)

    def set_value(self, key: str, raw: Any):
        """程序设置一个参数（测试 / 从文件加载用），等同用户在界面上改。"""
        p = P.BY_KEY[key]
        self._loading = True
        try:
            ok, v, _ = P.parse(p, raw)
            self._set_widget(key, v if ok else raw)
        finally:
            self._loading = False
        if p.kind in ("file", "dir"):
            self._widgets[key].combo.setEditText("" if raw is None else str(raw))
        self._edited(key)

    def save(self) -> bool:
        if self._errors:
            if self._ask:
                QMessageBox.warning(self, "保存", "有输入错误（红色行），请改正后再保存：\n" + "\n".join(self._errors.values()))
            return False
        file_vals, _ = self._reader() if self._reader is not None else P.read_file(self._path)
        vals = {k: v for k, v in file_vals.items()}
        vals.update(self._pending)
        changed = list(self._pending)
        if self._writer is not None:
            self._writer(vals)
        else:
            P.write_file(self._path, vals)
        warn = P.check_paths({**{k: v for k, v in self._saved.items()}, **self._pending})
        warn = [w for w in warn if any(k in w for k in changed)]
        self.reload()
        msg = f"已保存 {len(changed)} 项到 {self._path}。重启软件后生效。"
        self.saved.emit(msg)
        if warn and self._ask:
            QMessageBox.warning(self, "已保存（请核对路径）", msg + "\n\n" + "\n".join(warn))
        return True

    def _save_and_restart(self):
        if self._pending and not self.save():
            return
        if self._ask and QMessageBox.question(self, "重启软件", "现在重启软件使参数生效？\n（检测进行中请先停止）") != QMessageBox.Yes:
            return
        self.restart_requested.emit()

    def reset_selected(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        for r in rows:
            p = self._reg[r]
            if self._source.get(p.key) in ("外部", "配方"):
                continue
            self.set_value(p.key, p.default)

    def load_from_file(self, path: Optional[str] = None) -> int:
        """把另一个参数文件的值载入为“未保存的修改”（不直接写盘，核对后再保存）。返回载入的项数。"""
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "从文件加载参数", str(self._path.parent), "参数文件 (*.yaml *.yml)")
            if not path:
                return 0
        vals, errs = P.read_file(Path(path))
        n = 0
        for k, v in vals.items():
            if k not in self._widgets or self._source.get(k) in ("外部", "配方"):
                continue
            if not P.same(P.BY_KEY[k], v, self._pending.get(k, self._saved.get(k))):
                self.set_value(k, v)
                n += 1
        if self._ask:
            QMessageBox.information(self, "从文件加载", f"载入 {n} 项不同的参数（黄色，尚未保存）。"
                                    + ("\n\n" + "\n".join(errs) if errs else ""))
        return n

    def export_to_file(self, path: Optional[str] = None) -> Optional[str]:
        """导出全部参数（含默认值）——备份或带到另一台机器。"""
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "另存参数", str(self._path.parent / "params_export.yaml"),
                                                  "参数文件 (*.yaml)")
            if not path:
                return None
        vals = {k: self._pending.get(k, v) for k, v in self._saved.items()}
        P.write_file(Path(path), vals, only_changed=False, note="全部参数导出（含默认值）。")
        return path

    def compare_with_file(self, path: Optional[str] = None) -> list:
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "与文件比较", str(self._path.parent), "参数文件 (*.yaml *.yml)")
            if not path:
                return []
        other, errs = P.read_file(Path(path))
        mine = {k: self._pending.get(k, v) for k, v in self._saved.items()}
        d = P.diff(mine, other)
        if self._ask:
            if not d:
                text = "两边参数完全相同。"
            else:
                text = "\n".join(f"{p.key}（{p.label}）：本机 {P.display(p, a)}  ↔  文件 {P.display(p, b)}" for p, a, b in d)
            QMessageBox.information(self, f"与 {os.path.basename(path)} 比较：{len(d)} 项不同", text + ("\n\n" + "\n".join(errs) if errs else ""))
        return d

    def running_differs(self) -> list:
        """已保存但还没生效（需要重启）的参数。"""
        return [k for k, v in self._saved.items()
                if self._source.get(k) not in ("外部", "配方") and not P.same(P.BY_KEY[k], v, self._running.get(k))]
