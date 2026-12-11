# -*- coding: utf-8 -*-
"""数据库一键备份 / 恢复（2026-12-10）。

    python -m window.tool_db_backup            # 窗口
    python -m window.tool_db_backup --backup   # 直接备份一次（可放进 Windows 计划任务）

纯 Python 导出（不需要 mysqldump）：每张表的建表语句 + 全部数据，写成 .sql 再压缩成 .zip，
文件名带时间。恢复会先自动备份当前数据库，再整库覆盖。
备份目录：参数 XXP_BACKUP_DIR；没设时学习版放 userdata/backups，工厂机放 程序目录/backups。
"""
from __future__ import annotations

import datetime as _dt
import decimal
import io
import os
import sys
import time
import zipfile
from pathlib import Path
from typing import Callable, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

KEEP_DEFAULT = 30


def backup_dir() -> Path:
    v = (os.environ.get("XXP_BACKUP_DIR") or "").strip()
    if v:
        return Path(v)
    ud = ROOT.parent / "userdata"
    return (ud / "backups") if ud.is_dir() else (ROOT / "backups")


def _connect():
    from window.report_data import db_connect
    return db_connect()


def _lit(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, float, decimal.Decimal)):
        return repr(float(v)) if isinstance(v, float) else str(v)
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time, _dt.timedelta)):
        return "'" + str(v) + "'"
    if isinstance(v, (bytes, bytearray)):
        return "0x" + bytes(v).hex() if v else "''"
    s = str(v).replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n").replace("\r", "\\r").replace("\x00", "\\0")
    return "'" + s + "'"


def dump_sql(con, out: io.TextIOBase, progress: Optional[Callable[[str], None]] = None) -> dict:
    cur = con.cursor()
    cur.execute("SELECT DATABASE()")
    db = cur.fetchone()[0]
    cur.execute("SHOW FULL TABLES WHERE Table_type = 'BASE TABLE'")
    tables = [r[0] for r in cur.fetchall()]
    out.write(f"-- FOCtek AOI 数据库备份  {time.strftime('%Y-%m-%d %H:%M:%S')}  数据库 {db}\n")
    out.write("SET NAMES utf8mb4;\nSET FOREIGN_KEY_CHECKS=0;\n\n")
    counts = {}
    for t in tables:
        cur.execute(f"SHOW CREATE TABLE `{t}`")
        ddl = cur.fetchone()[1]
        out.write(f"DROP TABLE IF EXISTS `{t}`;\n{ddl};\n")
        cur.execute(f"SELECT * FROM `{t}`")
        cols = [d[0] for d in cur.description]
        n = 0
        batch: List[str] = []
        head = f"INSERT INTO `{t}` (" + ",".join(f"`{c}`" for c in cols) + ") VALUES\n"
        for row in cur.fetchall():
            batch.append("(" + ",".join(_lit(v) for v in row) + ")")
            n += 1
            if len(batch) >= 500:
                out.write(head + ",\n".join(batch) + ";\n")
                batch = []
        if batch:
            out.write(head + ",\n".join(batch) + ";\n")
        out.write("\n")
        counts[t] = n
        if progress:
            progress(f"{t}：{n} 行")
    out.write("SET FOREIGN_KEY_CHECKS=1;\n")
    return {"db": db, "tables": counts}


def backup(dest_dir: Optional[Path] = None, keep: int = KEEP_DEFAULT, progress=None) -> Path:
    d = Path(dest_dir or backup_dir())
    d.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    con = _connect()
    try:
        buf = io.StringIO()
        info = dump_sql(con, buf, progress)
    finally:
        con.close()
    path = d / f"xxp_db_{stamp}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr(f"xxp_db_{stamp}.sql", buf.getvalue().encode("utf-8"))
        z.writestr("说明.txt", (f"数据库 {info['db']} 备份于 {stamp}\n" + "\n".join(f"{k}: {v} 行" for k, v in info["tables"].items())
                              + "\n恢复：工具箱 → 数据库备份 → 选中这个文件 → 恢复。\n").encode("utf-8"))
    prune(d, keep)
    return path


def list_backups(d: Optional[Path] = None) -> List[Path]:
    d = Path(d or backup_dir())
    return sorted(d.glob("xxp_db_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True) if d.is_dir() else []


def prune(d: Path, keep: int) -> List[Path]:
    """只保留最新 keep 份（手动改名的文件不动）。"""
    old = list_backups(d)[keep:] if keep > 0 else []
    for p in old:
        try:
            p.unlink()
        except OSError:
            pass
    return old


def split_sql(text: str) -> List[str]:
    """按语句拆分（只认行尾的 ;，字符串里的 ; 因为每条 INSERT 一行一组值且以 ;\\n 结尾，不会被误拆）。"""
    out, cur = [], []
    for line in text.splitlines():
        if line.startswith("--") and not cur:
            continue
        cur.append(line)
        if line.rstrip().endswith(";"):
            s = "\n".join(cur).strip()
            if s and s != ";":
                out.append(s)
            cur = []
    if cur and "\n".join(cur).strip():
        out.append("\n".join(cur).strip())
    return out


def restore(path: Path, progress=None) -> Path:
    """先备份当前库，再整库覆盖为 path 里的内容。返回安全备份的路径。"""
    safety = backup(progress=progress)
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.endswith(".sql"))
        text = z.read(name).decode("utf-8")
    con = _connect()
    try:
        cur = con.cursor()
        stmts = split_sql(text)
        for i, s in enumerate(stmts):
            cur.execute(s)
            if progress and i % 20 == 0:
                progress(f"恢复中 {i + 1}/{len(stmts)}")
        con.commit()
    finally:
        con.close()
    return safety


# ---------------------------------------------------------------- 窗口
def _window():
    from PyQt5.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QMessageBox, QSpinBox
    from window import theme as T
    from window import tool_common as C

    class Backup(C.ToolWindow):
        def __init__(self):
            super().__init__("数据库备份", "把检测记录数据库（每盘、每片、每个缺陷）整库导出成一个压缩文件。"
                             "建议每周备份一次，或在升级程序、清理数据前备份。恢复会先自动备份当前数据，再整库覆盖。",
                             design=(980, 680), min_size=(720, 480))
            h = QHBoxLayout()
            h.addWidget(QLabel("备份目录"))
            self.ed = QLineEdit(str(C.remember("dbbak/dir", default=str(backup_dir()))))
            h.addWidget(self.ed, 1)
            h.addWidget(C.button("选择…", self._pick, "folder-open"))
            h.addWidget(C.button("打开", lambda: C.open_path(self._dir()), "folder"))
            h.addWidget(QLabel("最多保留"))
            self.sp = QSpinBox(); self.sp.setRange(1, 999); self.sp.setValue(int(C.remember("dbbak/keep", default=KEEP_DEFAULT)))
            self.sp.setSuffix(" 份")
            h.addWidget(self.sp)
            self.body.addLayout(h)
            h = QHBoxLayout()
            h.addWidget(C.button("立即备份", self.do_backup, "database-export", primary=True))
            h.addWidget(C.button("恢复选中的备份…", self.do_restore, "database-import"))
            h.addStretch(1)
            self.body.addLayout(h)
            self.tbl = C.new_table()
            self.body.addWidget(self.tbl, 1)
            self.refresh()

        def _dir(self) -> Path:
            return Path(self.ed.text())

        def _pick(self):
            d = C.ask_dir(self, "选择备份目录", "dbbak/dir", self._dir())
            if d:
                self.ed.setText(str(d)); self.refresh()

        def refresh(self):
            self.files = list_backups(self._dir())
            C.fill_table(self.tbl, ["备份文件", "时间", "大小"],
                         [(p.name, time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime)),
                           f"{p.stat().st_size / 2**20:.1f} MB") for p in self.files])
            self.say(f"{len(self.files)} 份备份，在 {self._dir()}")

        def do_backup(self):
            C.remember("dbbak/dir", str(self._dir())); C.remember("dbbak/keep", self.sp.value())
            try:
                p = backup(self._dir(), self.sp.value(), progress=lambda s: self.say("导出 " + s))
            except Exception as e:  # noqa: BLE001
                self.say(f"备份失败：{e}（数据库没启动？先用“系统健康检查”看看）", "err")
                return
            self.refresh()
            self.say(f"备份完成：{p}", "ok")

        def do_restore(self):
            rows = sorted({i.row() for i in self.tbl.selectedItems()})
            if not rows:
                QMessageBox.information(self, "恢复", "先在表格里选中一份备份。")
                return
            p = self.files[rows[0]]
            if QMessageBox.warning(self, "恢复数据库",
                                   f"把数据库恢复成 {p.name} 里的内容？\n\n当前数据库会先自动备份一份，然后被整库覆盖。"
                                   "检测软件正在运行时请先关掉。", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            try:
                safety = restore(p, progress=lambda s: self.say(s))
            except Exception as e:  # noqa: BLE001
                self.say(f"恢复失败：{e}", "err")
                return
            self.refresh()
            self.say(f"已恢复为 {p.name}。恢复前的数据已备份为 {safety.name}。", "ok")

    return Backup()


def main():
    if "--backup" in sys.argv:
        p = backup(progress=print)
        print("备份完成：", p)
        return
    from window import tool_common as C
    C.run_tool(_window)


if __name__ == "__main__":
    main()
