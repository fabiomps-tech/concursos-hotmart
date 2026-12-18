"""Banco de dados SQLite versionado (`data/cursos.db`).

Tabelas:
- posted_courses: catálogo publicado (sempre remonta o link Hotmart com src/sck do canal)
- published_videos: registro de vídeos por (course_id, platform)
- price_history: histórico diário de preços/lotes por course_key
- user_searches: buscas feitas no bot do Telegram
- bot_state: estado chave-valor auxiliar
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from affiliate import build_course_hotmart_link
from config import DB_PATH


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS posted_courses (
    course_id TEXT PRIMARY KEY,
    curso_num INTEGER NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    concurso TEXT NOT NULL,
    area TEXT NOT NULL,
    banca TEXT NOT NULL DEFAULT '',
    status_edital TEXT NOT NULL DEFAULT '',
    produtor TEXT NOT NULL DEFAULT '',
    price REAL,
    original_price REAL,
    installments TEXT NOT NULL DEFAULT '',
    garantia_dias INTEGER NOT NULL DEFAULT 7,
    beneficio_curto TEXT NOT NULL DEFAULT '',
    hotmart_url TEXT NOT NULL,
    hotmart_code TEXT NOT NULL DEFAULT '',
    image_url TEXT NOT NULL DEFAULT '',
    image_credit TEXT NOT NULL DEFAULT '',
    evergreen INTEGER NOT NULL DEFAULT 0,
    added_at TEXT NOT NULL,
    posted_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS published_videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    video_path TEXT NOT NULL DEFAULT '',
    remote_url TEXT NOT NULL DEFAULT '',
    remote_id TEXT NOT NULL DEFAULT '',
    voice_variant TEXT NOT NULL DEFAULT '',
    scheduled_for TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL,
    cancelled INTEGER NOT NULL DEFAULT 0,
    UNIQUE(course_id, platform, published_at)
);

CREATE TABLE IF NOT EXISTS price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_key TEXT NOT NULL,
    observed_date TEXT NOT NULL,
    price REAL,
    original_price REAL,
    installments TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL,
    UNIQUE(course_key, observed_date)
);

CREATE TABLE IF NOT EXISTS user_searches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query TEXT NOT NULL,
    user_id TEXT NOT NULL DEFAULT '',
    results_count INTEGER NOT NULL DEFAULT 0,
    searched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bot_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Camada de acesso ao SQLite `data/cursos.db`."""

    def __init__(self, db_path: Path | str = DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    # --- posted_courses ---
    def upsert_course(self, course: dict[str, Any]) -> None:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO posted_courses (
                    course_id, curso_num, slug, title, concurso, area, banca,
                    status_edital, produtor, price, original_price, installments,
                    garantia_dias, beneficio_curto, hotmart_url, hotmart_code,
                    image_url, image_credit, evergreen, added_at, posted_at, updated_at
                ) VALUES (
                    :course_id, :curso_num, :slug, :title, :concurso, :area, :banca,
                    :status_edital, :produtor, :price, :original_price, :installments,
                    :garantia_dias, :beneficio_curto, :hotmart_url, :hotmart_code,
                    :image_url, :image_credit, :evergreen, :added_at, :posted_at, :updated_at
                )
                ON CONFLICT(course_id) DO UPDATE SET
                    title = excluded.title,
                    concurso = excluded.concurso,
                    area = excluded.area,
                    banca = excluded.banca,
                    status_edital = excluded.status_edital,
                    produtor = excluded.produtor,
                    price = excluded.price,
                    original_price = excluded.original_price,
                    installments = excluded.installments,
                    garantia_dias = excluded.garantia_dias,
                    beneficio_curto = excluded.beneficio_curto,
                    hotmart_url = excluded.hotmart_url,
                    hotmart_code = excluded.hotmart_code,
                    image_url = excluded.image_url,
                    image_credit = excluded.image_credit,
                    evergreen = excluded.evergreen,
                    added_at = excluded.added_at,
                    updated_at = excluded.updated_at
                """,
                {
                    "course_id": course["course_id"],
                    "curso_num": int(course["curso_num"]),
                    "slug": course["slug"],
                    "title": course["title"],
                    "concurso": course["concurso"],
                    "area": course["area"],
                    "banca": course.get("banca", ""),
                    "status_edital": course.get("status_edital", ""),
                    "produtor": course.get("produtor", ""),
                    "price": course.get("price"),
                    "original_price": course.get("original_price"),
                    "installments": course.get("installments", ""),
                    "garantia_dias": int(course.get("garantia_dias", 7)),
                    "beneficio_curto": course.get("beneficio_curto", ""),
                    "hotmart_url": course["hotmart_url"],
                    "hotmart_code": course.get("hotmart_code", ""),
                    "image_url": course.get("image_url", ""),
                    "image_credit": course.get("image_credit", ""),
                    "evergreen": 1 if course.get("evergreen") else 0,
                    "added_at": course["added_at"],
                    "posted_at": course.get("posted_at", now),
                    "updated_at": now,
                },
            )

    def _hydrate_course(self, row: sqlite3.Row, channel: str = "vitrine") -> dict[str, Any]:
        item = dict(row)
        item["evergreen"] = bool(item["evergreen"])
        # Sempre remonta o link Hotmart com src/sck do canal atual
        item["tracked_url"] = build_course_hotmart_link(
            item["hotmart_url"],
            channel=channel,
            curso_num=item["curso_num"],
            slug=item["slug"],
        )
        return item

    def get_course(self, course_id: str, channel: str = "vitrine") -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM posted_courses WHERE course_id = ?", (course_id,)
            ).fetchone()
        return self._hydrate_course(row, channel=channel) if row else None

    def get_course_by_num(self, curso_num: int, channel: str = "vitrine") -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM posted_courses WHERE curso_num = ?", (int(curso_num),)
            ).fetchone()
        return self._hydrate_course(row, channel=channel) if row else None

    def list_courses(self, channel: str = "vitrine") -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM posted_courses ORDER BY curso_num ASC"
            ).fetchall()
        return [self._hydrate_course(r, channel=channel) for r in rows]

    def get_posted_course_ids(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT course_id FROM posted_courses").fetchall()
        return {r["course_id"] for r in rows}

    # --- published_videos ---
    def record_published_video(
        self,
        course_id: str,
        platform: str,
        video_path: str = "",
        remote_url: str = "",
        remote_id: str = "",
        voice_variant: str = "",
        scheduled_for: str = "",
        published_at: str | None = None,
    ) -> int:
        ts = published_at or _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO published_videos (
                    course_id, platform, video_path, remote_url, remote_id,
                    voice_variant, scheduled_for, published_at, cancelled
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    course_id,
                    platform,
                    video_path,
                    remote_url,
                    remote_id,
                    voice_variant,
                    scheduled_for,
                    ts,
                ),
            )
            return int(cur.lastrowid)

    def list_published_videos(
        self,
        platform: str | None = None,
        include_cancelled: bool = False,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if platform:
            clauses.append("platform = ?")
            params.append(platform)
        if not include_cancelled:
            clauses.append("cancelled = 0")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM published_videos {where} ORDER BY published_at DESC",
                params,
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_video_cancelled(self, course_id: str, platform: str = "youtube") -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE published_videos
                SET cancelled = 1
                WHERE course_id = ? AND platform = ? AND cancelled = 0
                """,
                (course_id, platform),
            )
            return cur.rowcount

    # --- price_history ---
    def record_price_snapshot(
        self,
        course_key: str,
        price: float | None,
        original_price: float | None = None,
        installments: str = "",
        observed_date: str | None = None,
    ) -> None:
        day = observed_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO price_history (
                    course_key, observed_date, price, original_price, installments, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(course_key, observed_date) DO UPDATE SET
                    price = excluded.price,
                    original_price = excluded.original_price,
                    installments = excluded.installments,
                    recorded_at = excluded.recorded_at
                """,
                (course_key, day, price, original_price, installments, now),
            )

    def get_price_history(self, course_key: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM price_history
                WHERE course_key = ?
                ORDER BY observed_date DESC
                """,
                (course_key,),
            ).fetchall()
        return [dict(r) for r in rows]

    # --- user_searches ---
    def log_user_search(self, query: str, user_id: str = "", results_count: int = 0) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_searches (query, user_id, results_count, searched_at)
                VALUES (?, ?, ?, ?)
                """,
                (query.strip(), str(user_id), int(results_count), _now_iso()),
            )

    def get_top_searches(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT LOWER(TRIM(query)) AS term, COUNT(*) AS total
                FROM user_searches
                WHERE TRIM(query) != ''
                GROUP BY term
                ORDER BY total DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    # --- bot_state ---
    def set_state(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO bot_state (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, str(value), _now_iso()),
            )

    def get_state(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM bot_state WHERE key = ?", (key,)
            ).fetchone()
        return row["value"] if row else default
