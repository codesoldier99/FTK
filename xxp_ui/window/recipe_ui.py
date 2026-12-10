# -*- coding: utf-8 -*-
"""配方（料号）界面（2026-12-09）。逻辑在 xxp_platform/recipes.py。

* RecipePicker：操作员用。主界面工具栏“料号”→ 大字号列表（可搜索）→ 选一个 → 确认 → 软件重启后按该料号开工。
* RecipeManager：管理员工具里的“配方（料号）”页。左边料号列表（★ = 当前料号），右边料号信息 +
  该料号的产品参数表（复用全部参数表的编辑器，只列产品参数）；新建 / 复制 / 删除 / 设为当前 / 导入 / 导出。
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from xxp_platform import params as P
from xxp_platform import recipes as R
from .param_editor import ParamEditor


def _item_text(r: R.Recipe, current: str) -> str:
    star = "★ " if r.part_no == current else "    "
    sub = " · ".join(x for x in (r.customer, r.note) if x)
    return f"{star}{r.part_no}    {r.name}" + (f"\n      {sub}" if sub else "")


# =============================================================================== 操作员：选料号

class RecipePicker(QDialog):
    """返回 exec_() == Accepted 时 self.part_no 为选中的料号。"""

    def __init__(self, parent=None, directory: Optional[Path] = None, current: str = "", running: str = ""):
        super().__init__(parent)
        self.setWindowTitle("选择料号")
        self.setStyleSheet("QWidget{font-family:'Microsoft YaHei';font-size:12pt}"
                           "QListWidget::item{padding:10px;border-bottom:1px solid #ddd}"
                           "QListWidget::item:selected{background:#1296db;color:white}")
        self.resize(760, 620)
        try:
            from . import theme as _T
            if _T.enabled():
                _T.style_dialog(self, design=(760, 620), min_size=(480, 400), fill=0.7)
                self.setStyleSheet(self.styleSheet() + (
                    f"QListWidget::item{{padding:10px;border-bottom:1px solid {_T.BORDER}}}"
                    f"QListWidget::item:selected{{background:{_T.PRIMARY};color:white}}"
                    "QWidget{font-size:11pt}"))
        except Exception:
            pass
        self.part_no = ""
        self._dir = directory
        self._current = current
        lay = QVBoxLayout(self)
        head = QLabel(f"当前料号：<b>{running or '（未选）'}</b>"
                      + (f"　　已选待重启：<b style='color:#d9822b'>{current}</b>" if current != running else ""))
        lay.addWidget(head)
        self.search = QLineEdit()
        self.search.setPlaceholderText("输入料号或名称筛选")
        self.search.textChanged.connect(self._fill)
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda *_: self._accept())
        lay.addWidget(self.list, 1)
        self.empty = QLabel("还没有配方。请管理员在“管理 → 配方（料号）”里新建。")
        self.empty.setStyleSheet("color:#888")
        lay.addWidget(self.empty)
        bb = QDialogButtonBox()
        self.ok = bb.addButton("切换到此料号", QDialogButtonBox.AcceptRole)
        bb.addButton("取消", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._recipes = R.list_recipes(directory)
        self._fill()

    def _fill(self):
        q = self.search.text().strip().lower()
        self.list.clear()
        for r in self._recipes:
            if q and q not in r.part_no.lower() and q not in r.name.lower() and q not in r.customer.lower():
                continue
            it = QListWidgetItem(_item_text(r, self._current))
            it.setData(Qt.UserRole, r.part_no)
            self.list.addItem(it)
            if r.part_no == self._current:
                self.list.setCurrentItem(it)
        self.empty.setVisible(not self._recipes)
        self.ok.setEnabled(self.list.count() > 0)

    def select(self, part_no: str) -> bool:
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == part_no:
                self.list.setCurrentRow(i)
                return True
        return False

    def _accept(self):
        it = self.list.currentItem()
        if it is None:
            return
        self.part_no = it.data(Qt.UserRole)
        self.accept()


# =============================================================================== 管理员：配方管理

class RecipeManager(QWidget):
    restart_requested = pyqtSignal()
    changed = pyqtSignal(str)              # 状态消息

    def __init__(self, parent=None, directory: Optional[Path] = None, params_path: Optional[Path] = None,
                 environ=None, ask=True, user: str = "admin"):
        super().__init__(parent)
        self._env = os.environ if environ is None else environ
        self._params_path = Path(params_path) if params_path else P.params_file()
        self._dir = Path(directory) if directory else R.recipe_dir(self._env, P.read_file(self._params_path)[0])
        self._ask = ask
        self._user = user
        self.recipe: Optional[R.Recipe] = None
        self.editor: Optional[ParamEditor] = None
        self._build()
        self.refresh()

    # ---------------------------------------------------------------- 界面
    def _build(self):
        lay = QVBoxLayout(self)
        intro = QLabel("每个料号一份产品参数（检测模型、判定、融合、曝光、扫描起点、对焦范围、焦面表）。"
                       "操作员在主界面“料号”里切换；切换后软件重启生效。机器参数（路径、IP、数据库……）在“全部参数”里。")
        intro.setWordWrap(True)
        intro.setStyleSheet("color:#555")
        lay.addWidget(intro)
        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        f = QFont(self.list.font())
        f.setPointSize(11)
        self.list.setFont(f)
        self.list.currentItemChanged.connect(lambda *_: self._open_selected())
        ll.addWidget(self.list, 1)
        row1, row2 = QHBoxLayout(), QHBoxLayout()
        self.btn_new = QPushButton("新建…")
        self.btn_new.setToolTip("用当前生效的产品参数新建一个料号")
        self.btn_copy = QPushButton("复制为…")
        self.btn_del = QPushButton("删除")
        self.btn_use = QPushButton("设为当前料号")
        self.btn_import = QPushButton("导入…")
        self.btn_export = QPushButton("导出…")
        for b in (self.btn_new, self.btn_copy, self.btn_del):
            row1.addWidget(b)
        for b in (self.btn_use, self.btn_import, self.btn_export):
            row2.addWidget(b)
        ll.addLayout(row1)
        ll.addLayout(row2)
        self.btn_new.clicked.connect(lambda: self.new_recipe())
        self.btn_copy.clicked.connect(lambda: self.copy_recipe())
        self.btn_del.clicked.connect(lambda: self.delete_recipe())
        self.btn_use.clicked.connect(lambda: self.use_recipe())
        self.btn_import.clicked.connect(lambda: self.import_recipe())
        self.btn_export.clicked.connect(lambda: self.export_recipe())
        split.addWidget(left)

        right = QWidget()
        self.rl = QVBoxLayout(right)
        self.rl.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        self.f_part = QLabel("—")
        self.f_part.setStyleSheet("font-size:13pt;font-weight:bold")
        self.f_name, self.f_customer, self.f_note = QLineEdit(), QLineEdit(), QLineEdit()
        self.f_meta = QLabel("")
        self.f_meta.setStyleSheet("color:#777")
        form.addRow("料号", self.f_part)
        form.addRow("名称", self.f_name)
        form.addRow("客户", self.f_customer)
        form.addRow("备注", self.f_note)
        self.btn_save_meta = QPushButton("保存名称 / 客户 / 备注")
        self.btn_save_meta.clicked.connect(lambda: self.save())
        form.addRow("", self.btn_save_meta)
        form.addRow("", self.f_meta)
        self.rl.addLayout(form)
        self.problems = QLabel("")
        self.problems.setWordWrap(True)
        self.problems.setStyleSheet("color:#c0392b")
        self.rl.addWidget(self.problems)
        self.editor_host = QVBoxLayout()
        self.rl.addLayout(self.editor_host, 1)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([320, 1000])
        lay.addWidget(split, 1)

    # ---------------------------------------------------------------- 数据
    def current(self) -> str:
        return R.selected_part_no(self._env, self._params_path)

    def refresh(self, select: Optional[str] = None):
        keep = select or (self.recipe.part_no if self.recipe else self.current())
        cur = self.current()
        self.list.blockSignals(True)
        self.list.clear()
        for r in R.list_recipes(self._dir):
            it = QListWidgetItem(_item_text(r, cur))
            it.setData(Qt.UserRole, r.part_no)
            self.list.addItem(it)
        self.list.blockSignals(False)
        row = next((i for i in range(self.list.count()) if self.list.item(i).data(Qt.UserRole) == keep), 0)
        if self.list.count():
            self.list.setCurrentRow(row)
            self._open_selected()
        else:
            self._show(None)
        for b in (self.btn_copy, self.btn_del, self.btn_use, self.btn_export):
            b.setEnabled(self.list.count() > 0)

    def _open_selected(self):
        it = self.list.currentItem()
        self._show(R.load(it.data(Qt.UserRole), self._dir) if it else None)

    def _show(self, r: Optional[R.Recipe]):
        self.recipe = r
        if self.editor is not None:
            self.editor.setParent(None)
            self.editor.deleteLater()
            self.editor = None
        for w in (self.f_name, self.f_customer, self.f_note, self.btn_save_meta):
            w.setEnabled(r is not None)
        if r is None:
            self.f_part.setText("—（没有配方，点“新建…”）")
            for w in (self.f_name, self.f_customer, self.f_note):
                w.clear()
            self.f_meta.clear()
            self.problems.clear()
            return
        cur = self.current()
        self.f_part.setText(r.part_no + ("　★ 当前料号" if r.part_no == cur else ""))
        self.f_name.setText(r.name)
        self.f_customer.setText(r.customer)
        self.f_note.setText(r.note)
        self.f_meta.setText(f"文件：{r.path}　　更新：{r.updated_at or '—'} {r.updated_by}")
        self.problems.setText("\n".join(r.problems))
        self.editor = ParamEditor(path=r.path, environ=self._env, ask=self._ask,
                                  keys=R.product_keys(), writer=self._write, reader=self._read)
        self.editor.restart_requested.connect(self.restart_requested)
        self.editor.btn_export.hide()              # 导出 / 加载用本页的按钮（带料号信息）
        self.editor_host.addWidget(self.editor)

    def _read(self):
        r = R.load(self.recipe.path) if self.recipe is not None else None
        return (dict(r.params), list(r.problems)) if r is not None else ({}, [])

    def _write(self, values):
        """参数表“保存”时调用：连同料号信息一起写进 <料号>.yaml。"""
        r = self.recipe
        r.name, r.customer, r.note = self.f_name.text().strip(), self.f_customer.text().strip(), self.f_note.text().strip()
        r.params = {k: v for k, v in values.items() if k in R.product_keys()}
        R.save(r, self._dir, by=self._user)
        self.changed.emit(f"已保存料号 {r.part_no}")
        if self.list.currentItem() is not None:
            self.list.currentItem().setText(_item_text(r, self.current()))

    def save(self) -> bool:
        """保存当前料号：参数表里的修改 + 名称 / 客户 / 备注。"""
        if self.recipe is None or self.editor is None:
            return False
        if self.editor.pending():
            return self.editor.save()
        vals, _ = self._read()
        self._write(vals)
        return True

    # ---------------------------------------------------------------- 操作
    def _ask_part(self, title: str, default: str = "") -> Optional[str]:
        while True:
            text, ok = QInputDialog.getText(self, title, "料号：", text=default)
            if not ok:
                return None
            ok2, msg = R.valid_part_no(text)
            if ok2 and R.recipe_path(text, self._dir).exists():
                ok2, msg = False, f"料号 {text.strip()} 已存在"
            if ok2:
                return text.strip()
            QMessageBox.warning(self, title, msg)
            default = text

    def new_recipe(self, part_no: Optional[str] = None, name: str = "") -> Optional[R.Recipe]:
        """用当前生效的产品参数（本机参数文件 + 默认值；外部设置的以实际值）新建。"""
        if part_no is None:
            part_no = self._ask_part("新建料号")
            if not part_no:
                return None
            name, _ = QInputDialog.getText(self, "新建料号", "名称（如 平凸透镜 Φ8）：")
        ok, msg = R.valid_part_no(part_no)
        if not ok or R.recipe_path(part_no, self._dir).exists():
            raise ValueError(msg or f"料号 {part_no} 已存在")
        file_vals, _ = P.read_file(self._params_path)
        cur = P.current_values(self._env)
        ext = set(P.external_keys(self._env))
        vals = {k: (cur[k] if k in ext else file_vals.get(k, P.BY_KEY[k].default)) for k in R.product_keys()}
        r = R.from_values(part_no, name, vals)
        R.save(r, self._dir, by=self._user)
        self.refresh(select=part_no)
        self.changed.emit(f"已新建料号 {part_no}")
        return r

    def copy_recipe(self, part_no: Optional[str] = None) -> Optional[R.Recipe]:
        src = self.recipe
        if src is None:
            return None
        if part_no is None:
            part_no = self._ask_part("复制料号", src.part_no + "-副本")
            if not part_no:
                return None
        r = R.Recipe(part_no=part_no, name=src.name, customer=src.customer, note=src.note, params=dict(src.params))
        R.save(r, self._dir, by=self._user)
        self.refresh(select=part_no)
        return r

    def delete_recipe(self) -> bool:
        r = self.recipe
        if r is None:
            return False
        if r.part_no == self.current():
            if self._ask:
                QMessageBox.warning(self, "删除料号", f"{r.part_no} 是当前料号，先切换到别的料号再删除。")
            return False
        if self._ask and QMessageBox.question(
                self, "删除料号", f"删除料号 {r.part_no}（{r.name}）？\n文件会改名为 .yaml.deleted，可恢复。") != QMessageBox.Yes:
            return False
        R.delete(r.part_no, self._dir)
        self.recipe = None
        self.refresh()
        return True

    def use_recipe(self) -> bool:
        """设为当前料号（写本机参数文件），可选立即重启。"""
        r = self.recipe
        if r is None:
            return False
        if self.editor is not None and self.editor.pending():
            if not self.editor.save():
                return False
        R.select(r.part_no, self._params_path)
        self.refresh(select=r.part_no)
        self.changed.emit(f"当前料号设为 {r.part_no}（重启后生效）")
        if self._ask and QMessageBox.question(self, "设为当前料号",
                                              f"已设为当前料号：{r.part_no}\n现在重启软件使其生效？") == QMessageBox.Yes:
            self.restart_requested.emit()
        return True

    def export_recipe(self, path: Optional[str] = None) -> Optional[str]:
        r = self.recipe
        if r is None:
            return None
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "导出料号", str(Path.home() / f"{r.part_no}.yaml"), "配方 (*.yaml)")
            if not path:
                return None
        shutil.copyfile(r.path, path)
        return path

    def import_recipe(self, path: Optional[str] = None) -> Optional[R.Recipe]:
        """导入别的机器导出的配方文件：校验后复制到配方目录（同名的先确认覆盖）。"""
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "导入料号", str(Path.home()), "配方 (*.yaml)")
            if not path:
                return None
        r = R.load(path)
        if r is None:
            return None
        ok, msg = R.valid_part_no(r.part_no)
        if not ok:
            if self._ask:
                QMessageBox.warning(self, "导入料号", msg)
            return None
        dst = R.recipe_path(r.part_no, self._dir)
        if dst.exists() and self._ask and QMessageBox.question(
                self, "导入料号", f"料号 {r.part_no} 已存在，覆盖？") != QMessageBox.Yes:
            return None
        R.save(r, self._dir, by=self._user)        # 重新写：机器参数 / 未知参数被丢弃，缺的产品参数补默认值
        self.refresh(select=r.part_no)
        if r.problems and self._ask:
            QMessageBox.information(self, "导入料号", "已导入，以下内容被忽略：\n" + "\n".join(r.problems))
        return r
