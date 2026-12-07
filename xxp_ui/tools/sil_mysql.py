# -*- coding: utf-8 -*-
"""孪生 SIL 用的本机 MySQL（免安装版，不装 Windows 服务、不需要管理员权限）。

和工厂一致：MySQL 8.2.0（工厂导出 doc/mysql.sql 的服务器版本）、端口 3306、root / 123456、库 xxp，
表结构逐字取自工厂导出（configs/schema_factory.sql），utf8mb4 + utf8mb4_0900_ai_ci、mysql_native_password。
datebase/DB.py 不设任何环境变量就能连上。

用法：
    python tools/sil_mysql.py start      # 第一次会初始化数据目录、建账号和库表
    python tools/sil_mysql.py status     # 连接信息 + 各表行数 + 最近几盘
    python tools/sil_mysql.py stop
    python tools/sil_mysql.py reset --yes   # 清空 xxp 库（重建表）
位置：MySQL 程序 XXP_MYSQL_HOME（默认 D:/FTK/tools 下版本最新的 mysql-8.*-winx64），
数据 XXP_MYSQL_DATA（默认程序目录旁的 mysql_data_xxp_<版本>）。
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "configs" / "schema_factory.sql"
PORT = int(os.environ.get("XXP_DB_PORT", "3306"))
USER, PASSWORD, DBNAME = "root", os.environ.get("XXP_DB_PASSWORD", "123456"), os.environ.get("XXP_DB_NAME", "xxp")


def mysql_home() -> Path:
    env = os.environ.get("XXP_MYSQL_HOME")
    if env:
        return Path(env)
    cands = [p for p in glob.glob(r"D:/FTK/tools/mysql-8.*-winx64") if (Path(p) / "bin" / "mysqld.exe").exists()]
    if cands:
        return Path(max(cands, key=lambda p: [int(x) for x in Path(p).name.split("-")[1].split(".")]))
    exe = shutil.which("mysqld")
    if exe:
        return Path(exe).resolve().parents[1]
    raise SystemExit("找不到 MySQL：请设 XXP_MYSQL_HOME 指向 mysql-8.x-winx64 目录")


def data_dir(home: Path) -> Path:
    ver = home.name.split("-")[1] if home.name.startswith("mysql-") else "x"
    return Path(os.environ.get("XXP_MYSQL_DATA") or (home.parent / f"mysql_data_xxp_{ver}"))


def ini_path(home: Path) -> Path:
    return data_dir(home).parent / f"{data_dir(home).name}.ini"


def err_path(home: Path) -> Path:
    return data_dir(home).parent / f"{data_dir(home).name}.err"


def port_open(port: int = PORT) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _write_ini(home: Path):
    dd = data_dir(home)
    ini = ini_path(home)
    ini.write_text(
        "[mysqld]\n"
        f"basedir={home.as_posix()}\n"
        f"datadir={dd.as_posix()}\n"
        f"port={PORT}\n"
        "bind-address=127.0.0.1\n"
        "mysqlx=OFF\n"
        "character-set-server=utf8mb4\n"
        "collation-server=utf8mb4_0900_ai_ci\n"
        "default_authentication_plugin=mysql_native_password\n"
        "disable-log-bin\n"
        "max_connections=200\n"
        f"log-error={err_path(home).as_posix()}\n"
        "[client]\n"
        f"port={PORT}\n"
        "default-character-set=utf8mb4\n",
        encoding="utf-8",
    )
    return ini


def _initialize(home: Path):
    dd = data_dir(home)
    if (dd / "mysql").exists():
        return False
    dd.parent.mkdir(parents=True, exist_ok=True)
    ini = _write_ini(home)
    print(f"[mysql] 初始化数据目录 {dd}")
    r = subprocess.run([str(home / "bin" / "mysqld.exe"), f"--defaults-file={ini}", "--initialize-insecure",
                        "--console"], capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        print(r.stdout[-2000:], r.stderr[-2000:])
        raise SystemExit("mysqld --initialize-insecure 失败")
    return True


def _connect(password, db=None):
    import pymysql

    return pymysql.connect(host="localhost", port=PORT, user=USER, password=password, database=db,
                           charset="utf8mb4", connect_timeout=3, autocommit=True)


def _setup_accounts_and_schema():
    import pymysql

    try:
        conn = _connect(PASSWORD)
    except pymysql.err.OperationalError:
        conn = _connect("")            # 刚初始化：root 无密码
        with conn.cursor() as c:
            c.execute(f"ALTER USER 'root'@'localhost' IDENTIFIED WITH mysql_native_password BY '{PASSWORD}'")
        print("[mysql] root@localhost 密码已设为工厂默认")
    with conn.cursor() as c:
        c.execute(f"CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED WITH mysql_native_password BY '{PASSWORD}'")
        c.execute("GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION")
        sql = SCHEMA.read_text(encoding="utf-8")
        for stmt in [s.strip() for s in sql.split(";")]:
            body = "\n".join(l for l in stmt.splitlines() if not l.strip().startswith("--")).strip()
            if body:
                c.execute(body)
    conn.close()


def start(wait_s: float = 60.0) -> bool:
    home = mysql_home()
    if port_open():
        try:
            _setup_accounts_and_schema()
            print(f"[mysql] 已在运行：localhost:{PORT}")
            return True
        except Exception as e:
            raise SystemExit(f"端口 {PORT} 已被占用，但不是本工具的 MySQL 或账号不对：{e}")
    _initialize(home)
    ini = _write_ini(home)
    cmd = [str(home / "bin" / "mysqld.exe"), f"--defaults-file={ini}"]
    kw = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, close_fds=True)
    if os.name == "nt":
        # 独立于启动它的窗口/进程树：关掉孪生或测试后 MySQL 仍在（和工厂的 MySQL 服务一样常驻）
        flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        try:
            subprocess.Popen(cmd, creationflags=flags | 0x01000000, **kw)     # CREATE_BREAKAWAY_FROM_JOB
        except OSError:
            subprocess.Popen(cmd, creationflags=flags, **kw)
    else:
        subprocess.Popen(cmd, start_new_session=True, **kw)
    t0 = time.time()
    while time.time() - t0 < wait_s:
        if port_open():
            break
        time.sleep(0.5)
    else:
        err = err_path(home)
        tail = err.read_text(errors="replace")[-1500:] if err.exists() else ""
        raise SystemExit(f"MySQL {wait_s:.0f}s 内没有起来。错误日志：\n{tail}")
    for _ in range(20):
        try:
            _setup_accounts_and_schema()
            break
        except Exception:
            time.sleep(0.5)
    else:
        _setup_accounts_and_schema()
    print(f"[mysql] 已启动：localhost:{PORT} 库 {DBNAME}（数据 {data_dir(home)}）")
    return True


def stop():
    home = mysql_home()
    if not port_open():
        print("[mysql] 没有在运行")
        return
    subprocess.run([str(home / "bin" / "mysqladmin.exe"), "-uroot", f"-p{PASSWORD}", "-h127.0.0.1", f"-P{PORT}",
                    "shutdown"], capture_output=True)
    for _ in range(40):
        if not port_open():
            print("[mysql] 已停止")
            return
        time.sleep(0.5)
    print("[mysql] 停止超时")


def status():
    if not port_open():
        print(f"[mysql] 未运行（localhost:{PORT}）")
        return 1
    conn = _connect(PASSWORD, DBNAME)
    with conn.cursor() as c:
        c.execute("SELECT VERSION()")
        print(f"[mysql] MySQL {c.fetchone()[0]}  localhost:{PORT}  库 {DBNAME}")
        for t in ("tray", "sample", "defection"):
            c.execute(f"SELECT COUNT(*) FROM {t}")
            print(f"  {t:10s} {c.fetchone()[0]} 行")
        c.execute("SHOW COLUMNS FROM tray LIKE 'Detect_duration'")   # 工厂原表没有，DB.py 首次连接时 ALTER 加上
        dur_col = "t.Detect_duration" if c.fetchone() else "NULL"
        c.execute(f"SELECT t.Tray_id, t.Detect_time, {dur_col}, COUNT(s.Sample_id), "
                  "SUM(s.quality=1), SUM(s.quality<>1) FROM tray t LEFT JOIN sample s ON s.Tray_id=t.Tray_id "
                  "GROUP BY t.Tray_id ORDER BY t.Tray_id DESC LIMIT 5")
        for r in c.fetchall():
            dur = f"{r[2]:.1f}s" if r[2] is not None else "-"
            print(f"  盘 {r[0]}  {r[1]}  用时 {dur}  样本 {r[3]}（合格 {r[4] or 0} / 不合格 {r[5] or 0}）")
    conn.close()
    return 0


def reset():
    conn = _connect(PASSWORD)
    with conn.cursor() as c:
        c.execute(f"DROP DATABASE IF EXISTS {DBNAME}")
    conn.close()
    _setup_accounts_and_schema()
    print(f"[mysql] 已清空并重建库 {DBNAME}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["start", "stop", "status", "reset"])
    ap.add_argument("--yes", action="store_true", help="reset 时确认")
    a = ap.parse_args(argv)
    if a.cmd == "start":
        start()
    elif a.cmd == "stop":
        stop()
    elif a.cmd == "status":
        return status()
    elif a.cmd == "reset":
        if not a.yes:
            raise SystemExit("reset 会删除 xxp 库全部数据，确认请加 --yes")
        reset()
    return 0


if __name__ == "__main__":
    sys.exit(main())
