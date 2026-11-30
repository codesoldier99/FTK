# -*- coding: utf-8 -*-
"""SQLite drop-in for SIL when Docker MySQL is unavailable."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


class SQLiteDBController:
    lock = threading.Lock()
    history_show_num = 4
    history_begin_num = 0

    def __init__(self, db_path: Optional[str] = None):
        path = Path(db_path or Path("sil_data") / "xxp_sil.db")
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.cursor = self.db.cursor()
        self._init_schema()
        print(f"Connected to sqlite {path}")

    def _init_schema(self):
        self.cursor.executescript(
            """
            CREATE TABLE IF NOT EXISTS tray (
              Tray_id INTEGER PRIMARY KEY AUTOINCREMENT,
              Detect_time TEXT NOT NULL,
              Detect_duration REAL
            );
            CREATE TABLE IF NOT EXISTS sample (
              Sample_id INTEGER PRIMARY KEY AUTOINCREMENT,
              Tray_id INTEGER NOT NULL,
              quality TEXT,
              pic_path TEXT,
              defection_num INTEGER,
              pos INTEGER
            );
            CREATE TABLE IF NOT EXISTS defection (
              Defection_id INTEGER PRIMARY KEY AUTOINCREMENT,
              Sample_id INTEGER NOT NULL,
              defection_type TEXT,
              defection_pos TEXT,
              defection_size REAL
            );
            """
        )
        self.db.commit()

    def _ensure_tray_duration_column(self):
        pass

    def databaseSearchAll(self):
        self.lock.acquire()
        try:
            self.cursor.execute("SELECT * FROM sample")
            return [dict(r) for r in self.cursor.fetchall()]
        finally:
            self.lock.release()

    def addNewTrayToDB(self):
        self.lock.acquire()
        try:
            self.cursor.execute(
                "INSERT INTO tray (Detect_time) VALUES (?)",
                (datetime.now().isoformat(sep=" ", timespec="seconds"),),
            )
            self.db.commit()
        finally:
            self.lock.release()

    def getLastTrayId(self):
        self.lock.acquire()
        try:
            self.cursor.execute("SELECT MAX(Tray_id) AS id FROM tray")
            row = self.cursor.fetchone()
            mid = row["id"] if row and row["id"] is not None else None
            return 1 if mid is None else int(mid) + 1
        finally:
            self.lock.release()

    def getLastSampleId(self):
        self.lock.acquire()
        try:
            self.cursor.execute("SELECT MAX(Sample_id) AS id FROM sample")
            row = self.cursor.fetchone()
            mid = row["id"] if row and row["id"] is not None else None
            return 1 if mid is None else int(mid) + 1
        finally:
            self.lock.release()

    def addNewSampleToDB(self, data):
        self.lock.acquire()
        try:
            # factory inserts tray lazily via getLastTrayId only — ensure tray row exists
            tid = data["Tray_id"]
            self.cursor.execute("SELECT Tray_id FROM tray WHERE Tray_id=?", (tid,))
            if self.cursor.fetchone() is None:
                self.cursor.execute(
                    "INSERT INTO tray (Tray_id, Detect_time) VALUES (?, ?)",
                    (tid, datetime.now().isoformat(sep=" ", timespec="seconds")),
                )
            self.cursor.execute(
                "INSERT INTO sample (Tray_id,quality,pic_path,pos,defection_num) VALUES (?,?,?,?,?)",
                (tid, data["quality"], data["pic_path"], data["pos"], data["defection_num"]),
            )
            self.db.commit()
        finally:
            self.lock.release()

    def addNewDefectionToDB(self, data):
        self.lock.acquire()
        try:
            pos = data["defection_pos"]
            if not isinstance(pos, str):
                pos = json.dumps(pos)
            self.cursor.execute(
                "INSERT INTO defection (Sample_id,defection_type,defection_pos,defection_size) VALUES (?,?,?,?)",
                (data["Sample_id"], data["defection_type"], pos, data["defection_size"]),
            )
            self.db.commit()
        finally:
            self.lock.release()

    def getTrayInfo(self):
        self.lock.acquire()
        try:
            self.cursor.execute(
                "SELECT * FROM tray ORDER BY Tray_id DESC LIMIT ? OFFSET ?",
                (self.history_show_num, self.history_begin_num),
            )
            results = [dict(r) for r in self.cursor.fetchall()]
        finally:
            self.lock.release()
        begin, show = self.history_begin_num, self.history_show_num
        self.history_begin_num += self.history_show_num
        return results, begin, show

    def getOneTray(self, Tray_id):
        self.lock.acquire()
        try:
            self.cursor.execute("SELECT * FROM tray WHERE Tray_id=?", (Tray_id,))
            return dict(self.cursor.fetchone())
        finally:
            self.lock.release()

    def getSampleBelongToTray(self, Tray_id):
        self.lock.acquire()
        try:
            self.cursor.execute("SELECT * FROM sample WHERE Tray_id=?", (Tray_id,))
            return [dict(r) for r in self.cursor.fetchall()]
        finally:
            self.lock.release()

    def getDefectionBelongToSample(self, Sample_id):
        self.lock.acquire()
        try:
            self.cursor.execute("SELECT * FROM defection WHERE Sample_id=?", (Sample_id,))
            return [dict(r) for r in self.cursor.fetchall()]
        finally:
            self.lock.release()

    def getTrayDetectTime(self, Tray_id):
        return str(self.getOneTray(Tray_id)["Detect_time"])

    def updateTrayDetectDuration(self, Tray_id, duration):
        self.lock.acquire()
        try:
            self.cursor.execute(
                "UPDATE tray SET Detect_duration=? WHERE Tray_id=?", (duration, Tray_id)
            )
            self.db.commit()
        finally:
            self.lock.release()

    def getTrayDetectDuration(self, Tray_id):
        row = self.getOneTray(Tray_id)
        return row.get("Detect_duration")

    def getDefectionByPos(self, Tray_id, pos):
        self.lock.acquire()
        try:
            self.cursor.execute(
                "SELECT Sample_id FROM sample WHERE Tray_id=? AND pos=?", (Tray_id, pos)
            )
            sid = self.cursor.fetchone()["Sample_id"]
            self.cursor.execute("SELECT * FROM defection WHERE Sample_id=?", (sid,))
            return [dict(r) for r in self.cursor.fetchall()]
        finally:
            self.lock.release()

    def countSampleOfTray(self, Tray_id) -> Tuple[int, int]:
        self.lock.acquire()
        try:
            self.cursor.execute(
                "SELECT SUM(CASE WHEN quality = 1 OR quality = '1' THEN 1 ELSE 0 END) AS g,"
                " SUM(CASE WHEN quality != 1 AND quality != '1' THEN 1 ELSE 0 END) AS b "
                "FROM sample WHERE Tray_id=?",
                (Tray_id,),
            )
            r = self.cursor.fetchone()
            return int(r["g"] or 0), int(r["b"] or 0)
        finally:
            self.lock.release()

    def countDefectionOfSample(self, Tray_id):
        self.lock.acquire()
        try:
            self.cursor.execute(
                """
                SELECT d.defection_type, COUNT(d.Defection_id) AS defect_count
                FROM tray t
                JOIN sample s ON t.Tray_id = s.Tray_id
                JOIN defection d ON s.Sample_id = d.Sample_id
                WHERE t.Tray_id = ?
                GROUP BY d.defection_type
                """,
                (Tray_id,),
            )
            return [dict(r) for r in self.cursor.fetchall()]
        finally:
            self.lock.release()

    def clearDB(self):
        self.lock.acquire()
        try:
            self.cursor.executescript(
                "DELETE FROM defection; DELETE FROM sample; DELETE FROM tray;"
            )
            self.db.commit()
        finally:
            self.lock.release()
