"""ربات پیام‌رسان ناشناس تلگرام

ویژگی‌ها:
- لینک اختصاصی ناشناس برای هر کاربر (قابل ریست)
- ارسال متن، عکس، ویس، ویدیو، موزیک، فایل، استیکر و ویدیو دایره‌ای
- پاسخ دوطرفه و مسدود کردن فرستنده زیر هر پیام
- سیستم دسترسی سه‌سطحی:
    سطح ۰: حالت ناشناس کامل (پیش‌فرض)
    سطح ۱: مشاهده هویت فرستنده (بدون حالت ناشناس)
    سطح ۲: دسترسی پیشرفته — مشاهده مشخصات کامل فرستنده
  ادمین‌ها از پنل مدیریت به کاربران دسترسی می‌دهند.
- پنل مدیریت دو ادمینه (از متغیر ADMIN_IDS)
- سرور Healthcheck داخلی برای اجرای رایگان روی Render.com
"""
import asyncio
import html
import io
import json
import logging
import os
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

# تضمین قرارگیری مسیر پوشه src و ریشه پروژه در sys.path
# برای سازگاری کامل هم با `python src/bot.py` و هم `python -m src.bot` در Render
_CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
_PARENT_DIR = os.path.dirname(_CURRENT_DIR)
for _p in (_CURRENT_DIR, _PARENT_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import ADMIN_IDS, BOT_TOKEN, DATABASE_PATH, PORT, RENDER_EXTERNAL_URL, is_admin
from database import Database
from keyboards import (
    BTN_ADMIN,
    BTN_SUPPORT,
    BTN_HELP,
    BTN_MY_LINK,
    BTN_SETTINGS,
    BTN_STATS,
    BTN_SUPPORT,
    admin_keyboard,
    admin_user_keyboard,
    admin_users_keyboard,
    back_keyboard,
    cancel_keyboard,
    confirm_block_keyboard,
    confirm_reset_keyboard,
    confirm_restore_keyboard,
    confirm_unblock_all_keyboard,
    link_keyboard,
    main_keyboard,
    message_actions_keyboard,
    report_user_action_keyboard,
    settings_keyboard,
    support_admin_keyboard,
)
from texts import (
    ADMIN_MENU_TEXT,
    ADMIN_STATS_TEXT,
    ANON_HEADER,
    ASK_MESSAGE_TEXT,
    BACKUP_AUTO_CAPTION,
    BACKUP_CONFIRM_PROMPT,
    BACKUP_INVALID_FILE,
    BACKUP_MANUAL_CAPTION,
    BACKUP_RESTORE_DONE,
    BAN_OK,
    BLOCKED_OK,
    BROADCAST_DONE,
    BROADCAST_PROMPT,
    CANCELLED,
    CONFIRM_BLOCK,
    CONFIRM_RESET,
    CONFIRM_UNBLOCK_ALL,
    DEFAULT_WELCOME,
    ERR_BANNED,
    ERR_CANNOT_SEND,
    ERR_LINK_INVALID,
    ERR_NO_TARGET,
    ERR_NOT_RECEIVING,
    ERR_SELF,
    ERR_SEND_FAILED,
    ERR_USER_NOT_FOUND,
    HELP_TEXT,
    LINK_RESET_OK,
    LINK_TEXT,
    MESSAGE_SENT,
    NO_ACCESS,
    NORMAL_HEADER,
    NORMAL_REPLY_HEADER,
    PERMISSION_DESCRIPTIONS,
    PERMISSION_GRANTED,
    PERMISSION_NAMES,
    PERMISSION_REVOKED,
    PERM_SET_OK,
    PROFILE_TEXT,
    RECEIVING_OFF,
    RECEIVING_ON,
    REPLY_HEADER,
    REPLY_PROMPT,
    REPORT_BAN,
    REPORT_BLOCK,
    REPORT_FIRST_USER,
    REPORT_INTERACTION,
    REPORT_LINK_RESET,
    REPORT_MESSAGE_HEADER,
    REPORT_NEW_USER,
    REPORT_PERMISSION,
    REPORT_RECEIVING,
    REPORT_UNBAN,
    REPORT_UNBLOCK_ALL,
    REPORT_WELCOME_DEL,
    REPORT_WELCOME_SET,
    REPORTING_OFF,
    REPORTING_ON,
    SENDER_INFO,
    SETTINGS_TEXT,
    START_TEXT,
    STATS_TEXT,
    SUPPORT_ADMIN_HEADER,
    SUPPORT_PROMPT,
    SUPPORT_REPLY_PROMPT,
    SUPPORT_REPLY_SENT,
    SUPPORT_SENT_OK,
    SUPPORT_USER_REPLY_HEADER,
    UNBAN_OK,
    UNBLOCKED_ALL_OK,
    UNKNOWN_COMMAND,
    USER_DETAIL_TEXT,
    WELCOME_DELETED_OK,
    WELCOME_PROMPT,
    WELCOME_SET_OK,
)

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

db: Database | None = None
BOT_USERNAME = ""


# ---------------------------------------------------------------------------
# سرور Healthcheck داخلی (برای Render.com — بدون نیاز به سرور خارجی)
# ---------------------------------------------------------------------------
def start_health_server(port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"OK")

        def do_HEAD(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    logger.info("Healthcheck server started on port %s", port)


def start_keep_alive(url: str, interval: int = 600) -> None:
    """پینگ دوره‌ای سرور برای جلوگیری از به خواب رفتن رندر در پلن رایگان"""
    if not url:
        return

    def _ping():
        import time
        import urllib.request
        logger.info("Keep-Alive self-pinger active for: %s", url)
        while True:
            time.sleep(interval)
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "BotKeepAlive/1.0"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    logger.info("Keep-Alive ping response: %d", resp.status)
            except Exception as exc:
                logger.debug("Keep-Alive ping note: %s", exc)

    thread = threading.Thread(target=_ping, daemon=True)
    thread.start()


# ---------------------------------------------------------------------------
# پشتیبان‌گیری و ارسال خودکار ۳ بار در روز
# ---------------------------------------------------------------------------
async def send_backup_file(bot_or_ctx, chat_id: int, caption_template: str) -> bool:
    """ساخت فایل بک‌آپ متنی JSON و ارسال به عنوان فایل سند به ادمین"""
    try:
        bot = getattr(bot_or_ctx, "bot", bot_or_ctx)
        data = await db.export_backup_data()
        json_bytes = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        now_str = datetime.now().strftime("%Y%m%d_%H%M")
        filename = f"backup_bot_{now_str}.json"
        caption = caption_template.format(
            date=data["exported_at"],
            users=len(data["users"]),
            messages=len(data["messages"]),
        )
        bio = io.BytesIO(json_bytes)
        bio.name = filename
        await bot.send_document(
            chat_id=chat_id,
            document=bio,
            filename=filename,
            caption=caption,
            parse_mode=ParseMode.HTML,
        )
        return True
    except Exception as exc:
        logger.error("Failed to send backup to %s: %s", chat_id, exc)
        return False


def start_auto_backup_loop(application) -> None:
    """ارسال خودکار فایل بک‌آپ دیتابیس به ادمین‌ها ۳ بار در روز (هر ۸ ساعت)"""
    async def _loop():
        # اولین ارسال ۳۰ ثانیه بعد از استارت برای اطمینان ادمین
        await asyncio.sleep(30)
        while True:
            logger.info("Executing scheduled 8-hour database backup...")
            for admin_id in ADMIN_IDS:
                await send_backup_file(application.bot, admin_id, BACKUP_AUTO_CAPTION)
            # خواب ۸ ساعت (۳ بار در شبانه‌روز)
            await asyncio.sleep(8 * 3600)

    asyncio.create_task(_loop())
    logger.info("Automatic 8-hour database backup background loop started.")


# ---------------------------------------------------------------------------
# توابع کمکی
# ---------------------------------------------------------------------------
def esc(text) -> str:
    return html.escape(str(text or ""))


def make_link(token: str) -> str:
    return f"https://t.me/{BOT_USERNAME}?start={token}"


def full_name(user_row: dict) -> str:
    name = user_row.get("first_name") or "بدون نام"
    if user_row.get("last_name"):
        name += f" {user_row['last_name']}"
    return name


def message_type(message) -> str:
    if message.text:
        return "text"
    if message.photo:
        return "photo"
    if message.voice:
        return "voice"
    if message.video:
        return "video"
    if message.audio:
        return "audio"
    if message.document:
        return "document"
    if message.sticker:
        return "sticker"
    if message.video_note:
        return "video_note"
    return "unknown"


def build_header(sender_row: dict, receiver_perm: int, is_reply: bool) -> str:
    """ساخت هدر پیام بر اساس سطح دسترسی گیرنده"""
    if receiver_perm >= 1:
        # دسترسی دارد: پیام بدون حالت ناشناس + مشخصات فرستنده
        title = NORMAL_REPLY_HEADER if is_reply else NORMAL_HEADER
        name = full_name(sender_row)
        if sender_row.get("username"):
            name += f" (@{sender_row['username']})"
        info = SENDER_INFO.format(name=esc(name), user_id=sender_row["user_id"])
        return f"{title}\n{info}"
    # حالت ناشناس کامل
    return REPLY_HEADER if is_reply else ANON_HEADER


async def forward_message(context, sender_row, receiver_row, message, is_reply=False) -> bool:
    """ارسال پیام به گیرنده بر اساس سطح دسترسی او"""
    receiver_id = receiver_row["user_id"]
    sender_id = sender_row["user_id"]
    perm = receiver_row["permission_level"]

    keyboard = message_actions_keyboard(sender_id, show_profile=(perm >= 2))

    # در سطح دسترسی ۱ و ۲ (افشای هویت و پیشرفته):
    # پیام مستقیماً و عادی به صورت Forward تلگرام ارسال می‌شود تا هویت و پیام فرستنده آشکار باشد
    if perm >= 1:
        try:
            await message.forward(chat_id=receiver_id)
            await context.bot.send_message(
                chat_id=receiver_id,
                text="💬 برای پاسخ یا مدیریت فرستنده:",
                reply_markup=keyboard,
            )
            await db.log_message(sender_id, receiver_id, message_type(message))
            return True
        except Exception as exc:
            logger.warning("Failed to direct forward message to %s: %s", receiver_id, exc)
            return False

    header = build_header(sender_row, perm, is_reply)

    try:
        if message.text:
            await context.bot.send_message(
                chat_id=receiver_id,
                text=f"{header}\n\n{esc(message.text)}",
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        elif message.photo:
            caption = header
            if message.caption:
                caption += f"\n\n{esc(message.caption)}"
            await context.bot.send_photo(
                chat_id=receiver_id,
                photo=message.photo[-1].file_id,
                caption=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        elif message.voice:
            caption = header
            if message.caption:
                caption += f"\n\n{esc(message.caption)}"
            await context.bot.send_voice(
                chat_id=receiver_id,
                voice=message.voice.file_id,
                caption=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        elif message.video:
            caption = header
            if message.caption:
                caption += f"\n\n{esc(message.caption)}"
            await context.bot.send_video(
                chat_id=receiver_id,
                video=message.video.file_id,
                caption=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        elif message.audio:
            caption = header
            if message.caption:
                caption += f"\n\n{esc(message.caption)}"
            await context.bot.send_audio(
                chat_id=receiver_id,
                audio=message.audio.file_id,
                caption=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        elif message.document:
            caption = header
            if message.caption:
                caption += f"\n\n{esc(message.caption)}"
            await context.bot.send_document(
                chat_id=receiver_id,
                document=message.document.file_id,
                caption=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        elif message.sticker:
            # استیکر کپشن ندارد: اول هدر با دکمه‌ها، بعد استیکر
            await context.bot.send_message(
                chat_id=receiver_id,
                text=header,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            await context.bot.send_sticker(chat_id=receiver_id, sticker=message.sticker.file_id)
        elif message.video_note:
            # ویدیو دایره‌ای هم کپشن ندارد
            await context.bot.send_message(
                chat_id=receiver_id,
                text=header,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            await context.bot.send_video_note(chat_id=receiver_id, video_note=message.video_note.file_id)
        else:
            return False
    except Exception as exc:
        logger.warning("Failed to forward message to %s: %s", receiver_id, exc)
        return False

    await db.log_message(sender_id, receiver_id, message_type(message))
    return True


def clear_states(context) -> None:
    for key in ("target_user_id", "reply_to", "editing_welcome", "broadcasting", "finding_user", "contacting_support", "replying_support", "pending_backup"):
        context.user_data.pop(key, None)


# ---------------------------------------------------------------------------
# گزارش‌گیری برای ادمین‌ها (قابل روشن/خاموش کردن از پنل مدیریت)
# ---------------------------------------------------------------------------
async def report_bot_interaction(context, user_row: dict, user_msg: str, bot_reply: str) -> None:
    """گزارش پیام‌های متفرقه کاربر و پاسخ داده‌شده توسط ربات به ادمین‌ها"""
    if not await is_reporting_enabled():
        return
    # پیام‌های خود ادمین‌ها به عنوان تعامل گزارش نشود تا اسپم نشود
    if is_admin(user_row["user_id"]):
        return
    text = REPORT_INTERACTION.format(
        name=esc(full_name(user_row)),
        user_id=user_row["user_id"],
        user_msg=esc(user_msg[:500]),
        bot_reply=esc(bot_reply[:800]),
    )
    kb = report_user_action_keyboard(user_row["user_id"])
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(
                chat_id=admin_id, text=text, parse_mode=ParseMode.HTML, reply_markup=kb
            )
        except Exception:
            pass


async def is_reporting_enabled() -> bool:
    return (await db.get_setting("reporting_enabled", "0")) == "1"


def contact_link(user_row: dict) -> str:
    """لینک ارتباط مستقیم با کاربر"""
    if user_row.get("username"):
        return f'<a href="https://t.me/{user_row["username"]}">@{user_row["username"]}</a>'
    return f'<a href="tg://user?id={user_row["user_id"]}">شروع چت مستقیم</a>'


async def report_to_admins(context, text: str, user_id: int | None = None) -> None:
    """ارسال گزارش متنی به همه ادمین‌ها (اگر گزارش‌گیری روشن باشد)"""
    if not await is_reporting_enabled():
        return
    kb = report_user_action_keyboard(user_id) if user_id else None
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(
                chat_id=admin_id, text=text, parse_mode=ParseMode.HTML, reply_markup=kb
            )
        except Exception:
            pass


async def report_message(context, sender_row, receiver_row, message, is_reply) -> None:
    """گزارش پیام کاربر به ادمین‌ها: مشخصات فرستنده و گیرنده + دکمه مدیریت + کپی خود پیام"""
    if not await is_reporting_enabled():
        return
    header = REPORT_MESSAGE_HEADER.format(
        sender_name=esc(full_name(sender_row)),
        sender_id=sender_row["user_id"],
        receiver_name=esc(full_name(receiver_row)),
        receiver_id=receiver_row["user_id"],
        reply_line="↩️ <b>نوع:</b> پاسخ به پیام" if is_reply else "↩️ <b>نوع:</b> پیام از طریق لینک",
    )
    kb = report_user_action_keyboard(sender_row["user_id"])
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(
                chat_id=admin_id, text=header, parse_mode=ParseMode.HTML, reply_markup=kb
            )
            await message.copy(chat_id=admin_id)
        except Exception:
            pass


async def report_first_message(context, sender_row) -> None:
    """گزارش اولین پیام کاربر: مشخصات کامل + عکس پروفایل + لینک ارتباط مستقیم + دکمه مدیریت"""
    if not await is_reporting_enabled():
        return
    stats = await db.get_user_stats(sender_row["user_id"])
    text = REPORT_FIRST_USER.format(
        name=esc(full_name(sender_row)),
        username=f"@{sender_row['username']}" if sender_row.get("username") else "—",
        user_id=sender_row["user_id"],
        contact=contact_link(sender_row),
        language=sender_row.get("language_code") or "—",
        created_at=sender_row["created_at"],
        last_seen=sender_row.get("last_seen") or "—",
        received=stats["received"],
        sent=stats["sent"],
        permission=PERMISSION_NAMES.get(sender_row["permission_level"], "بدون دسترسی"),
        status="🚫 مسدود" if sender_row["is_banned"] else "✅ فعال",
    )
    kb = report_user_action_keyboard(sender_row["user_id"])
    # عکس پروفایل کاربر
    photo_id = None
    try:
        photos = await context.bot.get_user_profile_photos(sender_row["user_id"], limit=1)
        if photos.photos:
            photo_id = photos.photos[0][-1].file_id
    except Exception:
        pass
    for admin_id in ADMIN_IDS:
        try:
            if photo_id:
                await context.bot.send_photo(
                    chat_id=admin_id, photo=photo_id, caption=text, parse_mode=ParseMode.HTML, reply_markup=kb
                )
            else:
                await context.bot.send_message(
                    chat_id=admin_id, text=text, parse_mode=ParseMode.HTML, reply_markup=kb
                )
        except Exception:
            pass
    await db.set_first_reported(sender_row["user_id"])


async def deliver(update, context, target_id: int, is_reply: bool) -> None:
    """تحویل پیام به کاربر مقصد با بررسی همه شرایط (مسدودی، خاموش بودن دریافت و...)"""
    message = update.message
    sender_row = await db.get_or_create_user(update.effective_user)

    if sender_row["is_banned"]:
        await message.reply_text(ERR_BANNED)
        clear_states(context)
        return

    receiver_row = await db.get_user_by_id(target_id)
    if receiver_row is None:
        await message.reply_text(ERR_USER_NOT_FOUND)
        clear_states(context)
        return

    if not receiver_row["is_receiving"]:
        await message.reply_text(ERR_NOT_RECEIVING)
        clear_states(context)
        return

    if await db.is_blocked(target_id, sender_row["user_id"]):
        await message.reply_text(ERR_CANNOT_SEND)
        clear_states(context)
        return

    ok = await forward_message(context, sender_row, receiver_row, message, is_reply=is_reply)
    if ok:
        # گزارش‌گیری برای ادمین‌ها: اولین پیام کاربر + کپی پیام
        if not sender_row.get("first_reported"):
            await report_first_message(context, sender_row)
        await report_message(context, sender_row, receiver_row, message, is_reply)
        await message.reply_text(MESSAGE_SENT)
    else:
        await message.reply_text(ERR_SEND_FAILED)
    clear_states(context)


# ---------------------------------------------------------------------------
# هندلرهای دکمه‌های کیبورد دائمی
# ---------------------------------------------------------------------------
async def show_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_row = await db.get_or_create_user(update.effective_user)
    link = make_link(user_row["link_token"])
    await update.message.reply_text(
        LINK_TEXT.format(link=link),
        parse_mode=ParseMode.HTML,
        reply_markup=link_keyboard(),
    )


async def show_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_row = await db.get_or_create_user(update.effective_user)
    await update.message.reply_text(
        SETTINGS_TEXT.format(
            receiving=RECEIVING_ON if user_row["is_receiving"] else RECEIVING_OFF,
            welcome="تنظیم شده ✅" if user_row["welcome_text"] else "پیش‌فرض",
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=settings_keyboard(bool(user_row["is_receiving"]), bool(user_row["welcome_text"])),
    )


async def show_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_row = await db.get_or_create_user(update.effective_user)
    stats = await db.get_user_stats(user_row["user_id"])
    await update.message.reply_text(
        STATS_TEXT.format(
            received=stats["received"],
            sent=stats["sent"],
            blocked=stats["blocked"],
            permission=PERMISSION_NAMES.get(user_row["permission_level"], "بدون دسترسی"),
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=back_keyboard(),
    )


async def show_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        HELP_TEXT, parse_mode=ParseMode.HTML, reply_markup=back_keyboard()
    )


async def show_support(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    clear_states(context)
    context.user_data["contacting_support"] = True
    await update.message.reply_text(
        SUPPORT_PROMPT,
        parse_mode=ParseMode.HTML,
        reply_markup=cancel_keyboard(),
    )


async def show_admin_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    if not is_admin(uid):
        msg = f"⛔️ شما دسترسی به پنل مدیریت ندارید.\n\n🆔 <b>آیدی عددی شما:</b> <code>{uid}</code>\n<i>برای دسترسی، این آیدی را در متغیر ADMIN_IDS تنظیم کنید.</i>"
        if update.callback_query:
            await update.callback_query.answer(NO_ACCESS, show_alert=True)
        else:
            await update.message.reply_text(msg, parse_mode=ParseMode.HTML)
        return
    text = ADMIN_MENU_TEXT
    markup = admin_keyboard(await is_reporting_enabled())
    if update.callback_query:
        await update.callback_query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    else:
        await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


BUTTON_ACTIONS = {
    BTN_MY_LINK: show_link,
    BTN_SETTINGS: show_settings,
    BTN_STATS: show_stats,
    BTN_SUPPORT: show_support,
    BTN_HELP: show_help,
    BTN_ADMIN: show_admin_menu,
}


# ---------------------------------------------------------------------------
# هندلرهای اصلی
# ---------------------------------------------------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    is_new_user = await db.get_user_by_id(user.id) is None
    user_row = await db.get_or_create_user(user)
    keyboard = main_keyboard(is_admin(user.id))

    if is_new_user:
        # گزارش ثبت کاربر جدید به ادمین‌ها با دکمه مدیریت
        await report_to_admins(
            context,
            REPORT_NEW_USER.format(
                name=esc(full_name(user_row)),
                username=f"@{user_row['username']}" if user_row.get("username") else "—",
                user_id=user_row["user_id"],
                contact=contact_link(user_row),
                language=user_row.get("language_code") or "—",
            ),
            user_id=user_row["user_id"],
        )

    # ورود از طریق لینک اختصاصی کاربر دیگر: /start <token>
    if context.args:
        token = context.args[0]
        target = await db.get_user_by_token(token)
        if target is None:
            await update.message.reply_text(ERR_LINK_INVALID, reply_markup=keyboard)
            return
        if target["user_id"] == user.id:
            await update.message.reply_text(ERR_SELF, reply_markup=keyboard)
            return
        if user_row["is_banned"]:
            await update.message.reply_text(ERR_BANNED, reply_markup=keyboard)
            return
        if not target["is_receiving"] or await db.is_blocked(target["user_id"], user.id):
            await update.message.reply_text(ERR_LINK_INVALID, reply_markup=keyboard)
            return

        clear_states(context)
        context.user_data["target_user_id"] = target["user_id"]
        welcome = target["welcome_text"] or DEFAULT_WELCOME
        await update.message.reply_text(
            f"{esc(welcome)}\n\n{ASK_MESSAGE_TEXT}",
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )
        return

    link = make_link(user_row["link_token"])
    await update.message.reply_text(
        START_TEXT.format(link=link),
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


async def unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        UNKNOWN_COMMAND,
        reply_markup=main_keyboard(is_admin(update.effective_user.id)),
    )


async def content_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """مدیریت همه پیام‌های محتوایی: متن، عکس، ویس، ویدیو، موزیک، فایل، استیکر، ویدیو دایره‌ای"""
    message = update.message
    user_data = context.user_data

    # دریافت و شناسایی فایل بک‌آپ ارسالی توسط ادمین برای بازیابی دیتابیس
    if is_admin(update.effective_user.id) and message.document and (message.document.file_name or "").lower().endswith(".json"):
        try:
            tg_file = await message.document.get_file()
            byte_data = await tg_file.download_as_bytearray()
            backup_dict = json.loads(byte_data.decode("utf-8"))
            if isinstance(backup_dict, dict) and "users" in backup_dict:
                user_data["pending_backup"] = backup_dict
                await message.reply_text(
                    BACKUP_CONFIRM_PROMPT.format(
                        date=backup_dict.get("exported_at", "نامشخص"),
                        users=len(backup_dict.get("users", [])),
                        blocked=len(backup_dict.get("blocked", [])),
                        messages=len(backup_dict.get("messages", [])),
                    ),
                    parse_mode=ParseMode.HTML,
                    reply_markup=confirm_restore_keyboard(),
                )
                return
        except Exception as exc:
            logger.warning("Failed to parse admin backup document: %s", exc)
            await message.reply_text(BACKUP_INVALID_FILE)
            return

    # حالت ویرایش متن خوش‌آمدگویی
    if user_data.get("editing_welcome"):
        if not message.text:
            await message.reply_text("⚠️ لطفاً متن خوش‌آمدگویی را به صورت متنی بفرستید.")
            return
        await db.set_welcome_text(update.effective_user.id, message.text)
        user_data.pop("editing_welcome", None)
        actor = await db.get_user_by_id(update.effective_user.id)
        await report_to_admins(
            context,
            REPORT_WELCOME_SET.format(
                name=esc(full_name(actor)),
                user_id=actor["user_id"],
                text=esc(message.text),
            ),
        )
        await message.reply_text(WELCOME_SET_OK)
        return

    # حالت پیام همگانی (فقط ادمین)
    if user_data.get("broadcasting"):
        user_data.pop("broadcasting", None)
        await broadcast_to_all(update, context, message)
        return

    # حالت جستجوی کاربر با آیدی عددی (فقط ادمین)
    if user_data.get("finding_user"):
        user_data.pop("finding_user", None)
        raw = (message.text or "").strip()
        if not raw.isdigit():
            await message.reply_text("⚠️ لطفاً فقط یک آیدی عددی معتبر ارسال کنید (مثال: <code>123456789</code>).", parse_mode=ParseMode.HTML)
            return
        target_id = int(raw)
        target = await db.get_user_by_id(target_id)
        if not target:
            await message.reply_text(f"❌ کاربری با آیدی عددی <code>{target_id}</code> در دیتابیس یافت نشد.", parse_mode=ParseMode.HTML)
            return
        stats = await db.get_user_stats(target_id)
        await message.reply_text(
            USER_DETAIL_TEXT.format(
                user_id=target["user_id"],
                name=esc(full_name(target)),
                username=f"@{target['username']}" if target["username"] else "—",
                language=target["language_code"] or "—",
                created_at=target["created_at"],
                last_seen=target["last_seen"] or "—",
                received=stats["received"],
                sent=stats["sent"],
                permission=PERMISSION_NAMES.get(target["permission_level"], "بدون دسترسی"),
                status="🚫 مسدود" if target["is_banned"] else "✅ فعال",
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_user_keyboard(target_id, bool(target["is_banned"])),
        )
        return

    # حالت ارسال پیام به پشتیبانی توسط کاربر
    if user_data.get("contacting_support"):
        user_data.pop("contacting_support", None)
        sender_row = await db.get_user_by_id(update.effective_user.id)
        header = SUPPORT_ADMIN_HEADER.format(
            name=esc(full_name(sender_row)),
            user_id=sender_row["user_id"],
            username=f"@{sender_row['username']}" if sender_row.get("username") else "—",
            contact=contact_link(sender_row),
        )
        kb = support_admin_keyboard(sender_row["user_id"])
        for aid in ADMIN_IDS:
            try:
                await context.bot.send_message(
                    chat_id=aid, text=header, parse_mode=ParseMode.HTML, reply_markup=kb
                )
                await message.copy(chat_id=aid)
            except Exception:
                pass
        await message.reply_text(SUPPORT_SENT_OK)
        await report_bot_interaction(
            context, sender_row, f"[پیام پشتیبانی] {message.text or message_type(message)}", SUPPORT_SENT_OK
        )
        return

    # حالت پاسخ ادمین به پیام پشتیبانی کاربر
    if user_data.get("replying_support"):
        target_uid = user_data.pop("replying_support")
        try:
            await context.bot.send_message(
                chat_id=target_uid,
                text=SUPPORT_USER_REPLY_HEADER,
                parse_mode=ParseMode.HTML,
            )
            await message.copy(chat_id=target_uid)
            await message.reply_text(SUPPORT_REPLY_SENT)
        except Exception as exc:
            await message.reply_text(f"⚠️ ارسال پاسخ به کاربر ناموفق بود: {exc}")
        return

    # دکمه‌های کیبورد دائمی پایین صفحه
    if message.text and message.text in BUTTON_ACTIONS:
        clear_states(context)
        await BUTTON_ACTIONS[message.text](update, context)
        # گزارش تعامل کلیک دکمه به ادمین
        user_row = await db.get_user_by_id(update.effective_user.id)
        if user_row:
            await report_bot_interaction(
                context, user_row, f"کلیک روی دکمه «{message.text}»", "نمایش بخش مربوطه"
            )
        return

    # پاسخ به پیام دریافتی
    if user_data.get("reply_to"):
        await deliver(update, context, user_data["reply_to"], is_reply=True)
        return

    # ارسال پیام به کاربر مقصد (از طریق لینک)
    if user_data.get("target_user_id"):
        await deliver(update, context, user_data["target_user_id"], is_reply=False)
        return

    # پیام متفرقه بدون مقصد (مثلاً چت عادی کاربر با ربات)
    await message.reply_text(ERR_NO_TARGET, parse_mode=ParseMode.HTML)
    user_row = await db.get_user_by_id(update.effective_user.id)
    if user_row:
        user_input_desc = message.text or f"رسانه ({message_type(message)})"
        await report_bot_interaction(context, user_row, user_input_desc, ERR_NO_TARGET)


async def broadcast_to_all(update, context, message) -> None:
    """ارسال پیام همگانی ادمین به همه کاربران"""
    user_ids = await db.get_all_user_ids()
    ok = fail = 0
    for uid in user_ids:
        try:
            await message.copy(chat_id=uid)
            ok += 1
        except Exception:
            fail += 1
    await update.message.reply_text(BROADCAST_DONE.format(ok=ok, fail=fail))


# ---------------------------------------------------------------------------
# هندلر دکمه‌های شیشه‌ای (Inline)
# ---------------------------------------------------------------------------
async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    user_id = update.effective_user.id
    user_data = context.user_data

    # ---------------- پاسخ به این پیام ----------------
    if data.startswith("reply:"):
        sender_id = int(data.split(":")[1])
        if not await db.message_exists(sender_id, user_id):
            await query.answer("⚠️ این پیام معتبر نیست.", show_alert=True)
            return
        if await db.is_blocked(user_id, sender_id):
            await query.answer("⚠️ این کاربر را مسدود کرده‌اید.", show_alert=True)
            return
        user_data.pop("target_user_id", None)
        user_data["reply_to"] = sender_id
        await query.message.reply_text(
            REPLY_PROMPT, parse_mode=ParseMode.HTML, reply_markup=cancel_keyboard()
        )
        return

    # ---------------- مسدود کردن فرستنده ----------------
    if data.startswith("block_confirm:"):
        sender_id = int(data.split(":")[1])
        await db.block_user(user_id, sender_id)
        actor = await db.get_user_by_id(user_id)
        target = await db.get_user_by_id(sender_id)
        await report_to_admins(
            context,
            REPORT_BLOCK.format(
                name=esc(full_name(actor)),
                user_id=user_id,
                target_name=esc(full_name(target)) if target else "—",
                target_id=sender_id,
            ),
        )
        await query.edit_message_text(BLOCKED_OK)
        return

    if data.startswith("block:"):
        sender_id = int(data.split(":")[1])
        await query.edit_message_text(
            CONFIRM_BLOCK, reply_markup=confirm_block_keyboard(sender_id)
        )
        return

    # ---------------- مشخصات کامل فرستنده (فقط سطح دسترسی ۲) ----------------
    if data.startswith("profile:"):
        sender_id = int(data.split(":")[1])
        me = await db.get_user_by_id(user_id)
        if me is None or me["permission_level"] < 2:
            await query.answer("⛔ برای مشاهده مشخصات کامل، دسترسی پیشرفته لازم است.", show_alert=True)
            return
        if not await db.message_exists(sender_id, user_id):
            await query.answer("⚠️ این پیام معتبر نیست.", show_alert=True)
            return
        target = await db.get_user_by_id(sender_id)
        if target is None:
            await query.answer(ERR_USER_NOT_FOUND, show_alert=True)
            return
        stats = await db.get_user_stats(sender_id)
        await query.message.reply_text(
            PROFILE_TEXT.format(
                user_id=target["user_id"],
                name=esc(full_name(target)),
                username=f"@{target['username']}" if target["username"] else "—",
                language=target["language_code"] or "—",
                created_at=target["created_at"],
                last_seen=target["last_seen"] or "—",
                received=stats["received"],
                sent=stats["sent"],
                permission=PERMISSION_NAMES.get(target["permission_level"], "بدون دسترسی"),
                status="🚫 مسدود" if target["is_banned"] else "✅ فعال",
            ),
            parse_mode=ParseMode.HTML,
        )
        return

    # ---------------- پاسخ ادمین به پشتیبانی ----------------
    if data.startswith("support:reply:"):
        if not is_admin(user_id):
            await query.answer(NO_ACCESS, show_alert=True)
            return
        target_uid = int(data.split(":")[-1])
        target_user = await db.get_user_by_id(target_uid)
        t_name = esc(full_name(target_user)) if target_user else "کاربر"
        context.user_data["replying_support"] = target_uid
        await query.message.reply_text(
            SUPPORT_REPLY_PROMPT.format(name=t_name, user_id=target_uid),
            parse_mode=ParseMode.HTML,
            reply_markup=cancel_keyboard(),
        )
        return

    # ---------------- انصراف ----------------
    if data == "cancel":
        clear_states(context)
        await query.edit_message_text(CANCELLED)
        return

    # ---------------- بازگشت به منوی اصلی ----------------
    if data == "back:main":
        clear_states(context)
        await query.edit_message_text("🏠 منوی اصلی")
        return

    # ---------------- تنظیمات ----------------
    if data.startswith("settings:"):
        await handle_settings_callback(update, context, data)
        return

    # ---------------- لینک ----------------
    if data.startswith("link:"):
        await handle_link_callback(update, context, data)
        return

    # ---------------- پنل مدیریت ----------------
    if data.startswith("admin:"):
        await handle_admin_callback(update, context, data)
        return


async def handle_settings_callback(update, context, data) -> None:
    query = update.callback_query
    user_id = update.effective_user.id
    user_row = await db.get_or_create_user(update.effective_user)

    if data == "settings:toggle":
        new_value = not bool(user_row["is_receiving"])
        await db.set_receiving(user_id, new_value)
        await report_to_admins(
            context,
            REPORT_RECEIVING.format(
                name=esc(full_name(user_row)),
                user_id=user_id,
                state="روشن" if new_value else "خاموش",
            ),
        )
        await query.edit_message_text(
            SETTINGS_TEXT.format(
                receiving=RECEIVING_ON if new_value else RECEIVING_OFF,
                welcome="تنظیم شده ✅" if user_row["welcome_text"] else "پیش‌فرض",
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=settings_keyboard(new_value, bool(user_row["welcome_text"])),
        )
        return

    if data == "settings:welcome":
        context.user_data["editing_welcome"] = True
        await query.message.reply_text(WELCOME_PROMPT, reply_markup=cancel_keyboard())
        return

    if data == "settings:welcome_del":
        await db.set_welcome_text(user_id, None)
        await report_to_admins(
            context,
            REPORT_WELCOME_DEL.format(name=esc(full_name(user_row)), user_id=user_id),
        )
        await query.edit_message_text(WELCOME_DELETED_OK)
        return

    if data == "settings:unblock_all":
        await query.edit_message_text(
            CONFIRM_UNBLOCK_ALL,
            parse_mode=ParseMode.HTML,
            reply_markup=confirm_unblock_all_keyboard(),
        )
        return

    if data == "settings:unblock_all_confirm":
        count = await db.unblock_all(user_id)
        await report_to_admins(
            context,
            REPORT_UNBLOCK_ALL.format(name=esc(full_name(user_row)), user_id=user_id, count=count),
        )
        await query.edit_message_text(UNBLOCKED_ALL_OK.format(count=count))
        return


async def handle_link_callback(update, context, data) -> None:
    query = update.callback_query
    user_id = update.effective_user.id

    if data == "link:reset":
        await query.edit_message_text(CONFIRM_RESET, reply_markup=confirm_reset_keyboard())
        return

    if data == "link:reset_confirm":
        token = await db.reset_link(user_id)
        actor = await db.get_user_by_id(user_id)
        await report_to_admins(
            context,
            REPORT_LINK_RESET.format(name=esc(full_name(actor)), user_id=user_id),
        )
        await query.edit_message_text(
            LINK_RESET_OK.format(link=make_link(token)),
            parse_mode=ParseMode.HTML,
        )
        return


async def handle_admin_callback(update, context, data) -> None:
    query = update.callback_query
    user_id = update.effective_user.id

    if not is_admin(user_id):
        await query.answer(NO_ACCESS, show_alert=True)
        return

    if data == "admin:menu":
        await query.edit_message_text(
            ADMIN_MENU_TEXT,
            parse_mode=ParseMode.HTML,
            reply_markup=admin_keyboard(await is_reporting_enabled()),
        )
        return

    if data == "admin:stats":
        stats = await db.get_global_stats()
        await query.edit_message_text(
            ADMIN_STATS_TEXT.format(users=stats["users"], messages=stats["messages"]),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_keyboard(await is_reporting_enabled()),
        )
        return

    if data == "admin:find_user":
        context.user_data["finding_user"] = True
        await query.message.reply_text(
            "🔍 لطفاً <b>آیدی عددی کاربر</b> (مثلاً <code>123456789</code>) را ارسال کنید:",
            parse_mode=ParseMode.HTML,
            reply_markup=cancel_keyboard(),
        )
        return

    if data == "admin:reporting":
        current = await db.get_setting("reporting_enabled", "0")
        new_value = "0" if current == "1" else "1"
        await db.set_setting("reporting_enabled", new_value)
        await query.answer(
            "📡 گزارش‌گیری روشن شد" if new_value == "1" else "📡 گزارش‌گیری خاموش شد"
        )
        await query.edit_message_text(
            ADMIN_MENU_TEXT,
            parse_mode=ParseMode.HTML,
            reply_markup=admin_keyboard(new_value == "1"),
        )
        return

    if data == "admin:backup_export":
        await query.answer("📦 در حال استخراج و ارسال فایل بک‌آپ...")
        ok = await send_backup_file(context, user_id, BACKUP_MANUAL_CAPTION)
        if not ok:
            await query.message.reply_text("❌ خطا در تولید یا ارسال فایل پشتیبان.")
        return

    if data == "admin:backup_restore_confirm":
        pending = context.user_data.pop("pending_backup", None)
        if not pending:
            await query.edit_message_text("⚠️ داده‌های فایل بک‌آپ منقضی شده‌اند. لطفاً فایل را دوباره بفرستید.")
            return
        res = await db.import_backup_data(pending)
        await query.edit_message_text(
            BACKUP_RESTORE_DONE.format(
                users=res["users"],
                blocked=res["blocked"],
                settings=res["settings"],
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_keyboard(await is_reporting_enabled()),
        )
        return

    if data.startswith("admin:users:"):
        page = int(data.split(":")[-1])
        per_page = 10
        users, total = await db.get_users_page(page, per_page)
        total_pages = max(1, (total + per_page - 1) // per_page)
        page = min(page, total_pages - 1)
        await query.edit_message_text(
            f"👥 <b>لیست کاربران</b> (صفحه {page + 1} از {total_pages})\n\nبرای مشاهده مشخصات و مدیریت دسترسی، روی کاربر کلیک کنید:",
            parse_mode=ParseMode.HTML,
            reply_markup=admin_users_keyboard(users, page, total_pages),
        )
        return

    if data.startswith("admin:user:"):
        target_id = int(data.split(":")[-1])
        target = await db.get_user_by_id(target_id)
        if target is None:
            await query.answer(ERR_USER_NOT_FOUND, show_alert=True)
            return
        stats = await db.get_user_stats(target_id)
        await query.edit_message_text(
            USER_DETAIL_TEXT.format(
                user_id=target["user_id"],
                name=esc(full_name(target)),
                username=f"@{target['username']}" if target["username"] else "—",
                language=target["language_code"] or "—",
                created_at=target["created_at"],
                last_seen=target["last_seen"] or "—",
                received=stats["received"],
                sent=stats["sent"],
                permission=PERMISSION_NAMES.get(target["permission_level"], "بدون دسترسی"),
                status="🚫 مسدود" if target["is_banned"] else "✅ فعال",
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_user_keyboard(target_id, bool(target["is_banned"])),
        )
        return

    if data.startswith("admin:perm:"):
        _, _, level, target_id = data.split(":")
        level = int(level)
        target_id = int(target_id)
        await db.set_permission(target_id, level)
        actor = await db.get_user_by_id(user_id)
        target = await db.get_user_by_id(target_id)
        await report_to_admins(
            context,
            REPORT_PERMISSION.format(
                name=esc(full_name(actor)),
                user_id=user_id,
                target_name=esc(full_name(target)) if target else "—",
                target_id=target_id,
                permission=PERMISSION_NAMES[level],
            ),
        )
        # اطلاع‌رسانی به کاربر
        try:
            if level == 0:
                await context.bot.send_message(target_id, PERMISSION_REVOKED)
            else:
                await context.bot.send_message(
                    target_id,
                    PERMISSION_GRANTED.format(
                        permission=PERMISSION_NAMES[level],
                        description=PERMISSION_DESCRIPTIONS.get(level, ""),
                    ),
                    parse_mode=ParseMode.HTML,
                )
        except Exception:
            pass
        await query.answer(PERM_SET_OK.format(permission=PERMISSION_NAMES[level]))
        # رفرش نمایش مشخصات کاربر
        await handle_admin_callback(update, context, f"admin:user:{target_id}")
        return

    if data.startswith("admin:ban:"):
        target_id = int(data.split(":")[-1])
        await db.set_banned(target_id, True)
        actor = await db.get_user_by_id(user_id)
        target = await db.get_user_by_id(target_id)
        await report_to_admins(
            context,
            REPORT_BAN.format(
                name=esc(full_name(actor)),
                user_id=user_id,
                target_name=esc(full_name(target)) if target else "—",
                target_id=target_id,
            ),
        )
        await query.answer(BAN_OK)
        await handle_admin_callback(update, context, f"admin:user:{target_id}")
        return

    if data.startswith("admin:unban:"):
        target_id = int(data.split(":")[-1])
        await db.set_banned(target_id, False)
        actor = await db.get_user_by_id(user_id)
        target = await db.get_user_by_id(target_id)
        await report_to_admins(
            context,
            REPORT_UNBAN.format(
                name=esc(full_name(actor)),
                user_id=user_id,
                target_name=esc(full_name(target)) if target else "—",
                target_id=target_id,
            ),
        )
        await query.answer(UNBAN_OK)
        await handle_admin_callback(update, context, f"admin:user:{target_id}")
        return

    if data == "admin:broadcast":
        context.user_data["broadcasting"] = True
        await query.message.reply_text(BROADCAST_PROMPT, reply_markup=cancel_keyboard())
        return


# ---------------------------------------------------------------------------
# راه‌اندازی
# ---------------------------------------------------------------------------
async def post_init(application) -> None:
    global db, BOT_USERNAME
    db = Database(DATABASE_PATH)
    await db.connect()
    me = await application.bot.get_me()
    BOT_USERNAME = me.username
    logger.info("Bot started as @%s", BOT_USERNAME)
    start_auto_backup_loop(application)


async def global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """مدیریت هوشمند خطاهای تلگرام برای جلوگیری از قطعی و کرش ربات"""
    logger.error("Unhandled telegram exception: %s", context.error)


def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("❌ متغیر محیطی BOT_TOKEN تنظیم نشده است!")

    # تنظیم صریح event loop برای سازگاری با Python 3.14 و نسخه‌های جدید Render
    try:
        asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    # سرور Healthcheck برای Render.com
    start_health_server(PORT)
    if RENDER_EXTERNAL_URL:
        start_keep_alive(RENDER_EXTERNAL_URL)

    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", show_admin_menu))
    application.add_handler(MessageHandler(filters.COMMAND, unknown_command))
    application.add_handler(CallbackQueryHandler(callback_handler))
    application.add_handler(
        MessageHandler(
            ~filters.COMMAND,
            content_handler,
        )
    )

    application.add_error_handler(global_error_handler)

    logger.info("Bot is running...")
    application.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
