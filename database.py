from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional
from uuid import uuid4


@dataclass(slots=True)
class Goal:
    id: int
    owner_id: int
    title: str
    target_amount: int
    currency: str
    current_amount: int
    is_shared: int
    share_token: Optional[str]
    plan_start_year: Optional[int]
    plan_start_month: Optional[int]
    plan_duration_months: Optional[int]
    created_at: str
    updated_at: str


class Database:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _table_exists(self, conn: sqlite3.Connection, name: str) -> bool:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name = ?",
            (name,),
        ).fetchone()
        return row is not None

    def _has_column(self, conn: sqlite3.Connection, table: str, column: str) -> bool:
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        return column in columns

    def init(self) -> None:
        with self._connect() as conn:
            if self._table_exists(conn, "users") and not self._has_column(conn, "users", "telegram_id"):
                conn.execute("ALTER TABLE users RENAME TO users_legacy")
            if self._table_exists(conn, "goals") and not self._has_column(conn, "goals", "owner_id"):
                conn.execute("ALTER TABLE goals RENAME TO goals_legacy")
            if not self._table_exists(conn, "contributions") and self._table_exists(conn, "deposits"):
                conn.execute("ALTER TABLE deposits RENAME TO deposits_legacy")
            if not self._table_exists(conn, "goal_participants") and self._table_exists(conn, "goal_members"):
                conn.execute("ALTER TABLE goal_members RENAME TO goal_members_legacy")

            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_id INTEGER NOT NULL UNIQUE,
                    username TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS goals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    target_amount INTEGER NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'RUB',
                    current_amount INTEGER NOT NULL DEFAULT 0,
                    is_shared INTEGER NOT NULL DEFAULT 0,
                    share_token TEXT UNIQUE,
                    plan_start_year INTEGER,
                    plan_start_month INTEGER,
                    plan_duration_months INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS goal_participants (
                    goal_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('owner', 'member')),
                    monthly_amount INTEGER,
                    PRIMARY KEY (goal_id, user_id),
                    FOREIGN KEY (goal_id) REFERENCES goals(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS contributions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    goal_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    amount INTEGER NOT NULL,
                    comment TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (goal_id) REFERENCES goals(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS withdrawals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    goal_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    amount INTEGER NOT NULL,
                    comment TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (goal_id) REFERENCES goals(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS monthly_reminders (
                    goal_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    year INTEGER NOT NULL,
                    month INTEGER NOT NULL,
                    sent_at TEXT NOT NULL,
                    PRIMARY KEY (goal_id, user_id, year, month),
                    FOREIGN KEY (goal_id) REFERENCES goals(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS monthly_reports (
                    goal_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    year INTEGER NOT NULL,
                    month INTEGER NOT NULL,
                    sent_at TEXT NOT NULL,
                    PRIMARY KEY (goal_id, user_id, year, month),
                    FOREIGN KEY (goal_id) REFERENCES goals(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS goal_reset_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    goal_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (goal_id) REFERENCES goals(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS contributions_archive (
                    id INTEGER NOT NULL,
                    reset_id INTEGER NOT NULL,
                    goal_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    amount INTEGER NOT NULL,
                    comment TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (goal_id) REFERENCES goals(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    FOREIGN KEY (reset_id) REFERENCES goal_reset_log(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS withdrawals_archive (
                    id INTEGER NOT NULL,
                    reset_id INTEGER NOT NULL,
                    goal_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    amount INTEGER NOT NULL,
                    comment TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (goal_id) REFERENCES goals(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    FOREIGN KEY (reset_id) REFERENCES goal_reset_log(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS goal_tip_sent (
                    goal_id INTEGER NOT NULL,
                    tip_index INTEGER NOT NULL,
                    sent_at TEXT NOT NULL,
                    PRIMARY KEY (goal_id, tip_index),
                    FOREIGN KEY (goal_id) REFERENCES goals(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS goal_tip_daily (
                    goal_id INTEGER NOT NULL,
                    date TEXT NOT NULL,
                    sent_at TEXT NOT NULL,
                    PRIMARY KEY (goal_id, date),
                    FOREIGN KEY (goal_id) REFERENCES goals(id) ON DELETE CASCADE
                );
                """
            )
            if self._table_exists(conn, "goal_participants") and not self._has_column(
                conn, "goal_participants", "monthly_amount"
            ):
                conn.execute("ALTER TABLE goal_participants ADD COLUMN monthly_amount INTEGER")
            if self._table_exists(conn, "goals") and not self._has_column(conn, "goals", "plan_start_year"):
                conn.execute("ALTER TABLE goals ADD COLUMN plan_start_year INTEGER")
            if self._table_exists(conn, "goals") and not self._has_column(conn, "goals", "plan_start_month"):
                conn.execute("ALTER TABLE goals ADD COLUMN plan_start_month INTEGER")
            if self._table_exists(conn, "goals") and not self._has_column(
                conn, "goals", "plan_duration_months"
            ):
                conn.execute("ALTER TABLE goals ADD COLUMN plan_duration_months INTEGER")

    def get_or_create_user(self, telegram_id: int, username: str | None) -> sqlite3.Row:
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM users WHERE telegram_id = ?",
                (telegram_id,),
            ).fetchone()
            if existing:
                if username is not None:
                    conn.execute(
                        "UPDATE users SET username = ? WHERE telegram_id = ?",
                        (username, telegram_id),
                    )
                return existing
            created_at = datetime.utcnow().isoformat()
            cur = conn.execute(
                """
                INSERT INTO users (telegram_id, username, created_at)
                VALUES (?, ?, ?)
                """,
                (telegram_id, username, created_at),
            )
            user_id = int(cur.lastrowid)
            return conn.execute(
                "SELECT * FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()

    def get_user_by_telegram_id(self, telegram_id: int) -> Optional[sqlite3.Row]:
        with self._connect() as conn:
            return conn.execute(
                "SELECT * FROM users WHERE telegram_id = ?",
                (telegram_id,),
            ).fetchone()

    def create_goal(
        self,
        owner_telegram_id: int,
        title: str,
        target_amount: int,
        currency: str,
    ) -> Goal:
        owner = self.get_or_create_user(owner_telegram_id, None)
        created_at = datetime.utcnow().isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO goals (
                    owner_id, title, target_amount, currency,
                    current_amount, is_shared, share_token,
                    plan_start_year, plan_start_month, plan_duration_months,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, 0, 0, NULL, NULL, NULL, NULL, ?, ?)
                """,
                (owner["id"], title, target_amount, currency, created_at, created_at),
            )
            goal_id = int(cur.lastrowid)
            conn.execute(
                """
                INSERT INTO goal_participants (goal_id, user_id, role)
                VALUES (?, ?, 'owner')
                """,
                (goal_id, owner["id"]),
            )
            row = conn.execute(
                """
                SELECT id, owner_id, title, target_amount, currency, current_amount,
                       is_shared, share_token, plan_start_year, plan_start_month,
                       plan_duration_months, created_at, updated_at
                FROM goals
                WHERE id = ?
                """,
                (goal_id,),
            ).fetchone()
        return Goal(**row)

    def set_goal_plan_period(
        self,
        goal_id: int,
        start_year: int,
        start_month: int,
        duration_months: int,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE goals
                SET plan_start_year = ?, plan_start_month = ?, plan_duration_months = ?, updated_at = ?
                WHERE id = ?
                """,
                (start_year, start_month, duration_months, datetime.utcnow().isoformat(), goal_id),
            )

    def list_goals_for_user(self, telegram_id: int) -> list[Goal]:
        user = self.get_user_by_telegram_id(telegram_id)
        if not user:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT g.id, g.owner_id, g.title, g.target_amount, g.currency, g.current_amount,
                       g.is_shared, g.share_token, g.plan_start_year, g.plan_start_month,
                       g.plan_duration_months, g.created_at, g.updated_at
                FROM goals g
                JOIN goal_participants gp ON gp.goal_id = g.id
                WHERE gp.user_id = ?
                ORDER BY g.created_at DESC
                """,
                (user["id"],),
            ).fetchall()
        return [Goal(**row) for row in rows]

    def get_goal(self, goal_id: int) -> Optional[Goal]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, owner_id, title, target_amount, currency, current_amount,
                       is_shared, share_token, plan_start_year, plan_start_month,
                       plan_duration_months, created_at, updated_at
                FROM goals
                WHERE id = ?
                """,
                (goal_id,),
            ).fetchone()
        return Goal(**row) if row else None

    def is_participant(self, telegram_id: int, goal_id: int) -> bool:
        user = self.get_user_by_telegram_id(telegram_id)
        if not user:
            return False
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM goal_participants
                WHERE goal_id = ? AND user_id = ?
                """,
                (goal_id, user["id"]),
            ).fetchone()
        return row is not None

    def add_participant(self, telegram_id: int, goal_id: int, role: str = "member") -> bool:
        user = self.get_or_create_user(telegram_id, None)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO goal_participants (goal_id, user_id, role)
                VALUES (?, ?, ?)
                """,
                (goal_id, user["id"], role),
            )
            conn.execute(
                "UPDATE goals SET is_shared = 1, updated_at = ? WHERE id = ?",
                (datetime.utcnow().isoformat(), goal_id),
            )
            row = conn.execute(
                """
                SELECT 1 FROM goal_participants
                WHERE goal_id = ? AND user_id = ?
                """,
                (goal_id, user["id"]),
            ).fetchone()
        return row is not None

    def is_owner(self, telegram_id: int, goal_id: int) -> bool:
        user = self.get_user_by_telegram_id(telegram_id)
        if not user:
            return False
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM goals WHERE id = ? AND owner_id = ?",
                (goal_id, user["id"]),
            ).fetchone()
        return row is not None

    def list_goal_participants(self, goal_id: int) -> Iterable[sqlite3.Row]:
        with self._connect() as conn:
            return conn.execute(
                """
                SELECT u.id AS user_id, u.telegram_id, u.username, gp.role, gp.monthly_amount
                FROM goal_participants gp
                JOIN users u ON u.id = gp.user_id
                WHERE gp.goal_id = ?
                ORDER BY gp.role DESC, u.username
                """,
                (goal_id,),
            ).fetchall()

    def get_participant(self, goal_id: int, user_id: int) -> Optional[sqlite3.Row]:
        with self._connect() as conn:
            return conn.execute(
                """
                SELECT u.id AS user_id, u.telegram_id, u.username, gp.role, gp.monthly_amount
                FROM goal_participants gp
                JOIN users u ON u.id = gp.user_id
                WHERE gp.goal_id = ? AND gp.user_id = ?
                """,
                (goal_id, user_id),
            ).fetchone()

    def set_participant_monthly(self, goal_id: int, user_id: int, amount: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE goal_participants
                SET monthly_amount = ?
                WHERE goal_id = ? AND user_id = ?
                """,
                (amount, goal_id, user_id),
            )

    def get_goal_monthly_total(self, goal_id: int) -> int:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(monthly_amount), 0) AS total
                FROM goal_participants
                WHERE goal_id = ?
                """,
                (goal_id,),
            ).fetchone()
        return int(row["total"]) if row else 0

    def list_plan_participants(self) -> Iterable[sqlite3.Row]:
        with self._connect() as conn:
            return conn.execute(
                """
                SELECT
                    g.id AS goal_id,
                    g.title AS goal_title,
                    g.currency AS currency,
                    g.plan_start_year,
                    g.plan_start_month,
                    g.plan_duration_months,
                    gp.monthly_amount,
                    u.id AS user_id,
                    u.telegram_id,
                    u.username
                FROM goal_participants gp
                JOIN goals g ON g.id = gp.goal_id
                JOIN users u ON u.id = gp.user_id
                WHERE gp.monthly_amount IS NOT NULL AND gp.monthly_amount > 0
                ORDER BY g.id
                """
            ).fetchall()

    def list_goal_ids(self) -> list[int]:
        with self._connect() as conn:
            rows = conn.execute("SELECT id FROM goals ORDER BY id").fetchall()
        return [int(row["id"]) for row in rows]

    def get_sent_tip_indices(self, goal_id: int) -> set[int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT tip_index FROM goal_tip_sent WHERE goal_id = ?",
                (goal_id,),
            ).fetchall()
        return {int(row["tip_index"]) for row in rows}

    def mark_tip_sent(self, goal_id: int, tip_index: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO goal_tip_sent (goal_id, tip_index, sent_at)
                VALUES (?, ?, ?)
                """,
                (goal_id, tip_index, datetime.utcnow().isoformat()),
            )

    def clear_tip_history(self, goal_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM goal_tip_sent WHERE goal_id = ?", (goal_id,))

    def is_tip_sent_today(self, goal_id: int, date_str: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM goal_tip_daily WHERE goal_id = ? AND date = ?",
                (goal_id, date_str),
            ).fetchone()
        return row is not None

    def mark_tip_sent_today(self, goal_id: int, date_str: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO goal_tip_daily (goal_id, date, sent_at)
                VALUES (?, ?, ?)
                """,
                (goal_id, date_str, datetime.utcnow().isoformat()),
            )

    def mark_monthly_reminder_sent(
        self,
        goal_id: int,
        user_id: int,
        year: int,
        month: int,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO monthly_reminders (goal_id, user_id, year, month, sent_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (goal_id, user_id, year, month, datetime.utcnow().isoformat()),
            )

    def is_monthly_reminder_sent(
        self,
        goal_id: int,
        user_id: int,
        year: int,
        month: int,
    ) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM monthly_reminders
                WHERE goal_id = ? AND user_id = ? AND year = ? AND month = ?
                """,
                (goal_id, user_id, year, month),
            ).fetchone()
        return row is not None

    def mark_monthly_report_sent(
        self,
        goal_id: int,
        user_id: int,
        year: int,
        month: int,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO monthly_reports (goal_id, user_id, year, month, sent_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (goal_id, user_id, year, month, datetime.utcnow().isoformat()),
            )

    def is_monthly_report_sent(
        self,
        goal_id: int,
        user_id: int,
        year: int,
        month: int,
    ) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM monthly_reports
                WHERE goal_id = ? AND user_id = ? AND year = ? AND month = ?
                """,
                (goal_id, user_id, year, month),
            ).fetchone()
        return row is not None

    def reset_goal_stats(self, goal_id: int) -> int:
        now = datetime.utcnow().isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO goal_reset_log (goal_id, created_at) VALUES (?, ?)",
                (goal_id, now),
            )
            reset_id = int(cur.lastrowid)
            conn.execute(
                """
                INSERT INTO contributions_archive (id, reset_id, goal_id, user_id, amount, comment, created_at)
                SELECT id, ?, goal_id, user_id, amount, comment, created_at
                FROM contributions
                WHERE goal_id = ?
                """,
                (reset_id, goal_id),
            )
            conn.execute(
                """
                INSERT INTO withdrawals_archive (id, reset_id, goal_id, user_id, amount, comment, created_at)
                SELECT id, ?, goal_id, user_id, amount, comment, created_at
                FROM withdrawals
                WHERE goal_id = ?
                """,
                (reset_id, goal_id),
            )
            conn.execute("DELETE FROM contributions WHERE goal_id = ?", (goal_id,))
            conn.execute("DELETE FROM withdrawals WHERE goal_id = ?", (goal_id,))
            conn.execute(
                "UPDATE goals SET current_amount = 0, updated_at = ? WHERE id = ?",
                (now, goal_id),
            )
        return reset_id

    def restore_goal_stats(self, goal_id: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id FROM goal_reset_log
                WHERE goal_id = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (goal_id,),
            ).fetchone()
            if not row:
                return False
            reset_id = int(row["id"])
            conn.execute(
                """
                INSERT INTO contributions (id, goal_id, user_id, amount, comment, created_at)
                SELECT id, goal_id, user_id, amount, comment, created_at
                FROM contributions_archive
                WHERE reset_id = ?
                """,
                (reset_id,),
            )
            conn.execute(
                """
                INSERT INTO withdrawals (id, goal_id, user_id, amount, comment, created_at)
                SELECT id, goal_id, user_id, amount, comment, created_at
                FROM withdrawals_archive
                WHERE reset_id = ?
                """,
                (reset_id,),
            )
            conn.execute("DELETE FROM contributions_archive WHERE reset_id = ?", (reset_id,))
            conn.execute("DELETE FROM withdrawals_archive WHERE reset_id = ?", (reset_id,))
            conn.execute("DELETE FROM goal_reset_log WHERE id = ?", (reset_id,))
            total = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) AS total FROM contributions WHERE goal_id = ?",
                (goal_id,),
            ).fetchone()
            total_withdraw = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) AS total FROM withdrawals WHERE goal_id = ?",
                (goal_id,),
            ).fetchone()
            current_amount = int(total["total"]) - int(total_withdraw["total"])
            if current_amount < 0:
                current_amount = 0
            conn.execute(
                "UPDATE goals SET current_amount = ?, updated_at = ? WHERE id = ?",
                (current_amount, datetime.utcnow().isoformat(), goal_id),
            )
        return True

    def ensure_share_token(self, goal_id: int) -> str:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT share_token FROM goals WHERE id = ?",
                (goal_id,),
            ).fetchone()
            if row and row["share_token"]:
                return str(row["share_token"])
            token = uuid4().hex
            conn.execute(
                "UPDATE goals SET share_token = ?, is_shared = 1, updated_at = ? WHERE id = ?",
                (token, datetime.utcnow().isoformat(), goal_id),
            )
            return token

    def get_goal_by_share_token(self, token: str) -> Optional[Goal]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, owner_id, title, target_amount, currency, current_amount,
                       is_shared, share_token, plan_start_year, plan_start_month,
                       plan_duration_months, created_at, updated_at
                FROM goals
                WHERE share_token = ?
                """,
                (token,),
            ).fetchone()
        return Goal(**row) if row else None

    def add_contribution(
        self,
        telegram_id: int,
        goal_id: int,
        amount: int,
        comment: Optional[str],
    ) -> None:
        user = self.get_or_create_user(telegram_id, None)
        now = datetime.utcnow().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO contributions (goal_id, user_id, amount, comment, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (goal_id, user["id"], amount, comment, now),
            )
            conn.execute(
                """
                UPDATE goals
                SET current_amount = current_amount + ?, updated_at = ?
                WHERE id = ?
                """,
                (amount, now, goal_id),
            )

    def add_withdrawal(
        self,
        telegram_id: int,
        goal_id: int,
        amount: int,
        comment: Optional[str],
    ) -> None:
        user = self.get_or_create_user(telegram_id, None)
        now = datetime.utcnow().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO withdrawals (goal_id, user_id, amount, comment, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (goal_id, user["id"], amount, comment, now),
            )
            conn.execute(
                """
                UPDATE goals
                SET current_amount = MAX(0, current_amount - ?), updated_at = ?
                WHERE id = ?
                """,
                (amount, now, goal_id),
            )

    def get_contributions_for_month(
        self,
        goal_id: int,
        year: int,
        month: int,
    ) -> dict[int, int]:
        month_key = f"{year:04d}-{month:02d}"
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT user_id, COALESCE(SUM(amount), 0) AS total
                FROM contributions
                WHERE goal_id = ? AND strftime('%Y-%m', created_at) = ?
                GROUP BY user_id
                """,
                (goal_id, month_key),
            ).fetchall()
        return {int(row["user_id"]): int(row["total"]) for row in rows}

    def get_contributions_summary(self, goal_id: int) -> Iterable[sqlite3.Row]:
        with self._connect() as conn:
            return conn.execute(
                """
                SELECT u.username, u.telegram_id, COALESCE(SUM(c.amount), 0) AS total
                FROM contributions c
                JOIN users u ON u.id = c.user_id
                WHERE c.goal_id = ?
                GROUP BY c.user_id
                ORDER BY total DESC
                """,
                (goal_id,),
            ).fetchall()

    def get_goal_owner(self, goal_id: int) -> Optional[sqlite3.Row]:
        with self._connect() as conn:
            return conn.execute(
                """
                SELECT u.*
                FROM users u
                JOIN goals g ON g.owner_id = u.id
                WHERE g.id = ?
                """,
                (goal_id,),
            ).fetchone()

