"""مدیریت دیتابیس SQLite با aiosqlite"""
import os
import secrets
from datetime import datetime, timezone

import aiosqlite


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _new_token() -> str:
    """ساخت توکن یکتای لینک ناشناس"""
    return secrets.token_urlsafe(10)


class Database:
    """کلاس مدیریت دیتابیس ربات"""

    def __init__(self, path: str):
        self.path = path
        self.db: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        self.db = await aiosqlite.connect(self.path)
        self.db.row_factory = aiosqlite.Row
        await self.db.execute("PRAGMA journal_mode=WAL")
        await self.db.execute("PRAGMA foreign_keys=ON")
        await self._create_tables()
        await self._migrate()
        await self.db.commit()

    async def close(self) -> None:
        if self.db is not None:
            await self.db.close()

    async def _create_tables(self) -> None:
        await self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                last_name TEXT,
                language_code TEXT,
                link_token TEXT UNIQUE NOT NULL,
                is_receiving INTEGER NOT NULL DEFAULT 1,
                welcome_text TEXT,
                permission_level INTEGER NOT NULL DEFAULT 0,
                is_banned INTEGER NOT NULL DEFAULT 0,
                first_reported INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                last_seen TEXT
            );
            CREATE TABLE IF NOT EXISTS blocked (
                blocker_id INTEGER NOT NULL,
                blocked_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (blocker_id, blocked_id)
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER NOT NULL,
                receiver_id INTEGER NOT NULL,
                message_type TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bot_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )

    async def _migrate(self) -> None:
        """مهاجرت دیتابیس‌های قدیمی (افزودن ستون‌های جدید)"""
        try:
            await self.db.execute(
                "ALTER TABLE users ADD COLUMN first_reported INTEGER NOT NULL DEFAULT 0"
            )
            await self.db.commit()
        except Exception:
            pass  # ستون از قبل وجود دارد

    # ------------------------------------------------------------------
    # کاربران
    # ------------------------------------------------------------------
    async def get_or_create_user(self, user) -> dict:
        """دریافت کاربر یا ساخت آن در صورت نبود + به‌روزرسانی اطلاعات"""
        existing = await self.get_user_by_id(user.id)
        if existing is None:
            now = _now()
            await self.db.execute(
                """INSERT INTO users
                   (user_id, username, first_name, last_name, language_code,
                    link_token, created_at, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (user.id, user.username, user.first_name, user.last_name,
                 user.language_code, _new_token(), now, now),
            )
            await self.db.commit()
            return await self.get_user_by_id(user.id)

        await self.db.execute(
            """UPDATE users
               SET username = ?, first_name = ?, last_name = ?,
                   language_code = ?, last_seen = ?
               WHERE user_id = ?""",
            (user.username, user.first_name, user.last_name,
             user.language_code, _now(), user.id),
        )
        await self.db.commit()
        return await self.get_user_by_id(user.id)

    async def get_user_by_id(self, user_id: int) -> dict | None:
        cursor = await self.db.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        )
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def get_user_by_token(self, token: str) -> dict | None:
        cursor = await self.db.execute(
            "SELECT * FROM users WHERE link_token = ?", (token,)
        )
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def reset_link(self, user_id: int) -> str:
        token = _new_token()
        await self.db.execute(
            "UPDATE users SET link_token = ? WHERE user_id = ?", (token, user_id)
        )
        await self.db.commit()
        return token

    async def set_receiving(self, user_id: int, value: bool) -> None:
        await self.db.execute(
            "UPDATE users SET is_receiving = ? WHERE user_id = ?",
            (1 if value else 0, user_id),
        )
        await self.db.commit()

    async def set_welcome_text(self, user_id: int, text: str | None) -> None:
        await self.db.execute(
            "UPDATE users SET welcome_text = ? WHERE user_id = ?", (text, user_id)
        )
        await self.db.commit()

    async def set_permission(self, user_id: int, level: int) -> None:
        """تنظیم سطح دسترسی کاربر: 0 ناشناس | 1 مشاهده هویت | 2 مشخصات کامل"""
        await self.db.execute(
            "UPDATE users SET permission_level = ? WHERE user_id = ?",
            (level, user_id),
        )
        await self.db.commit()

    async def set_banned(self, user_id: int, value: bool) -> None:
        await self.db.execute(
            "UPDATE users SET is_banned = ? WHERE user_id = ?",
            (1 if value else 0, user_id),
        )
        await self.db.commit()

    # ------------------------------------------------------------------
    # مسدود کردن کاربران
    # ------------------------------------------------------------------
    async def is_blocked(self, blocker_id: int, blocked_id: int) -> bool:
        cursor = await self.db.execute(
            "SELECT 1 FROM blocked WHERE blocker_id = ? AND blocked_id = ?",
            (blocker_id, blocked_id),
        )
        return await cursor.fetchone() is not None

    async def block_user(self, blocker_id: int, blocked_id: int) -> None:
        await self.db.execute(
            "INSERT OR IGNORE INTO blocked (blocker_id, blocked_id, created_at) VALUES (?, ?, ?)",
            (blocker_id, blocked_id, _now()),
        )
        await self.db.commit()

    async def unblock_user(self, blocker_id: int, blocked_id: int) -> None:
        await self.db.execute(
            "DELETE FROM blocked WHERE blocker_id = ? AND blocked_id = ?",
            (blocker_id, blocked_id),
        )
        await self.db.commit()

    async def unblock_all(self, blocker_id: int) -> int:
        cursor = await self.db.execute(
            "SELECT COUNT(*) AS c FROM blocked WHERE blocker_id = ?", (blocker_id,)
        )
        count = (await cursor.fetchone())["c"]
        await self.db.execute(
            "DELETE FROM blocked WHERE blocker_id = ?", (blocker_id,)
        )
        await self.db.commit()
        return count

    # ------------------------------------------------------------------
    # پیام‌ها
    # ------------------------------------------------------------------
    async def log_message(self, sender_id: int, receiver_id: int, message_type: str) -> None:
        await self.db.execute(
            "INSERT INTO messages (sender_id, receiver_id, message_type, created_at) VALUES (?, ?, ?, ?)",
            (sender_id, receiver_id, message_type, _now()),
        )
        await self.db.commit()

    async def message_exists(self, sender_id: int, receiver_id: int) -> bool:
        """بررسی اینکه آیا این دو کاربر قبلاً به هم پیام داده‌اند (ضد سوءاستفاده از دکمه‌ها)"""
        cursor = await self.db.execute(
            "SELECT 1 FROM messages WHERE sender_id = ? AND receiver_id = ? LIMIT 1",
            (sender_id, receiver_id),
        )
        return await cursor.fetchone() is not None

    # ------------------------------------------------------------------
    # آمار
    # ------------------------------------------------------------------
    async def get_user_stats(self, user_id: int) -> dict:
        cursor = await self.db.execute(
            "SELECT COUNT(*) AS c FROM messages WHERE receiver_id = ?", (user_id,)
        )
        received = (await cursor.fetchone())["c"]
        cursor = await self.db.execute(
            "SELECT COUNT(*) AS c FROM messages WHERE sender_id = ?", (user_id,)
        )
        sent = (await cursor.fetchone())["c"]
        cursor = await self.db.execute(
            "SELECT COUNT(*) AS c FROM blocked WHERE blocker_id = ?", (user_id,)
        )
        blocked = (await cursor.fetchone())["c"]
        return {"received": received, "sent": sent, "blocked": blocked}

    async def get_global_stats(self) -> dict:
        cursor = await self.db.execute("SELECT COUNT(*) AS c FROM users")
        users = (await cursor.fetchone())["c"]
        cursor = await self.db.execute("SELECT COUNT(*) AS c FROM messages")
        messages = (await cursor.fetchone())["c"]
        return {"users": users, "messages": messages}

    async def get_users_page(self, page: int, per_page: int = 10) -> tuple[list, int]:
        cursor = await self.db.execute("SELECT COUNT(*) AS c FROM users")
        total = (await cursor.fetchone())["c"]
        offset = page * per_page
        cursor = await self.db.execute(
            "SELECT * FROM users ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (per_page, offset),
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows], total

    async def get_all_user_ids(self) -> list[int]:
        cursor = await self.db.execute("SELECT user_id FROM users")
        rows = await cursor.fetchall()
        return [r["user_id"] for r in rows]

    # ------------------------------------------------------------------
    # تنظیمات سراسری ربات (مثل گزارش‌گیری)
    # ------------------------------------------------------------------
    async def get_setting(self, key: str, default: str = "0") -> str:
        cursor = await self.db.execute(
            "SELECT value FROM bot_settings WHERE key = ?", (key,)
        )
        row = await cursor.fetchone()
        return row["value"] if row else default

    async def set_setting(self, key: str, value: str) -> None:
        await self.db.execute(
            "INSERT INTO bot_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await self.db.commit()

    async def set_first_reported(self, user_id: int) -> None:
        await self.db.execute(
            "UPDATE users SET first_reported = 1 WHERE user_id = ?", (user_id,)
        )
        await self.db.commit()
