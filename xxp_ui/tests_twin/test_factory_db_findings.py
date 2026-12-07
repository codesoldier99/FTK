"""缺陷写库（2026-12-07 孪生发现并修复）。

原来：window/ui.py 写 str((x, y)) → "(x, y)" 不是合法 JSON，工厂表 defection_pos 是 json 列 → MySQL 3140；
datebase/DB.py acquire/release 之间没有 try/finally → 锁泄漏，之后所有数据库操作永久卡住。
现在：ui.py 写 json.dumps([x, y])；DB.py 全部改成 with self.lock。
"""
import json
import threading

import pymysql
import pytest

from conftest import mysql_up

pytestmark = pytest.mark.mysql


@pytest.fixture
def db():
    if not mysql_up():
        pytest.skip("本机没有 MySQL")
    from datebase.DB import DBController
    d = DBController()
    yield d
    with d.lock:
        d.cursor.execute("DELETE FROM defection WHERE Sample_id = 0")
        d.db.commit()


def test_ui_writes_valid_json_position(db, monkeypatch):
    import window.ui as UI
    written = []
    monkeypatch.setattr(db, "addNewDefectionToDB", lambda data: written.append(data) or type(db).addNewDefectionToDB(db, data))
    fake = type("W", (), {"myDatabase": db})()
    UI.MyWindow.saveDefectionsToDB(fake, 0, [{"defection_type": "chipping", "defection_pos": (812.5, 1030.0),
                                             "defection_size": 3.0}])
    assert json.loads(written[0]["defection_pos"]) == [812.5, 1030.0]
    with db.lock:
        db.cursor.execute("SELECT defection_pos FROM defection WHERE Sample_id = 0")
        assert json.loads(db.cursor.fetchone()["defection_pos"]) == [812.5, 1030.0]


def test_failed_sql_releases_lock(db):
    with pytest.raises(pymysql.err.OperationalError) as e:
        db.addNewDefectionToDB({"Sample_id": 0, "defection_type": "scratch",
                                "defection_pos": "(12.5, 30.0)", "defection_size": 3.0})
    assert e.value.args[0] == 3140
    t = threading.Thread(target=db.getLastTrayId, daemon=True)
    t.start()
    t.join(5)
    assert not t.is_alive(), "SQL 报错后锁没有释放"
