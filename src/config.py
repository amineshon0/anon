"""تنظیمات و پیکربندی ربات

همه مقادیر از متغیرهای محیطی (فایل .env یا تنظیمات Render) خوانده می‌شوند.
"""
import os

from dotenv import load_dotenv

load_dotenv()

# توکن ربات از BotFather
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()


def _parse_admin_ids(raw: str) -> list[int]:
    """تبدیل رشته ADMIN_IDS به لیست آیدی‌های عددی (با کاما جدا شده)"""
    ids = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            ids.append(int(part))
    return ids


# آیدی عددی دو ادمین (با کاما جدا شده در .env)
ADMIN_IDS = _parse_admin_ids(os.getenv("ADMIN_IDS", ""))

# پورت سرور Healthcheck (برای Render.com)
PORT = int(os.getenv("PORT", "10000"))

# مسیر دیتابیس SQLite
DATABASE_PATH = os.getenv("DATABASE_PATH", "data/bot.db")

# کلید مخفی برای تولید توکن‌های پایدار و قطعی لینک ناشناس (تغییرناپذیر در ری‌استارت)
TOKEN_SECRET = os.getenv("TOKEN_SECRET", "telegram_anon_bot_secure_secret_key_2026")

# آدرس عمومی سرور در Render (برای پینگ خودکار و بیدار نگه‌داشتن)
RENDER_EXTERNAL_URL = os.getenv("RENDER_EXTERNAL_URL", "").strip()


def is_admin(user_id: int) -> bool:
    """بررسی ادمین بودن کاربر"""
    return user_id in ADMIN_IDS
