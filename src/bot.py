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
import html
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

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

from config import BOT_TOKEN, DATABASE_PATH, PORT, is_admin
from database import Database
from keyboards import (
    BTN_ADMIN,
    BTN_HELP,
    BTN_MY_LINK,
    BTN_SETTINGS,
    BTN_STATS,
    admin_keyboard,
    admin_user_keyboard,
    admin_users_keyboard,
    back_keyboard,
    cancel_keyboard,
    confirm_block_keyboard,
    confirm_reset_keyboard,
    confirm_unblock_all_keyboard,
    link_keyboard,
    main_keyboard,
    message_actions_keyboard,
    settings_keyboard,
)
from texts import (
    ADMIN_MENU_TEXT,
    ADMIN_STATS_TEXT,
    ANON_HEADER,
    ASK_MESSAGE_TEXT,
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
    SENDER_INFO,
    SETTINGS_TEXT,
    START_TEXT,
    STATS_TEXT,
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

        def log_message(self, *args):
            pass

    server = HTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    logger.info("Healthcheck server started on port %s", port)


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
    """ارسال پیام به گیرنده با هدر مناسب بر اساس سطح دسترسی او"""
    receiver_id = receiver_row["user_id"]
    sender_id = sender_row["user_id"]
    perm = receiver_row["permission_level"]

    header = build_header(sender_row, perm, is_reply)
    keyboard = message_actions_keyboard(sender_id, show_profile=(perm >= 2))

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
    for key in ("target_user_id", "reply_to", "editing_welcome", "broadcasting"):
        context.user_data.pop(key, None)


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


async def show_admin_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        await update.message.reply_text(NO_ACCESS)
        return
    await update.message.reply_text(
        ADMIN_MENU_TEXT, parse_mode=ParseMode.HTML, reply_markup=admin_keyboard()
    )


BUTTON_ACTIONS = {
    BTN_MY_LINK: show_link,
    BTN_SETTINGS: show_settings,
    BTN_STATS: show_stats,
    BTN_HELP: show_help,
    BTN_ADMIN: show_admin_menu,
}


# ---------------------------------------------------------------------------
# هندلرهای اصلی
# ---------------------------------------------------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    user_row = await db.get_or_create_user(user)
    keyboard = main_keyboard(is_admin(user.id))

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

    # حالت ویرایش متن خوش‌آمدگویی
    if user_data.get("editing_welcome"):
        if not message.text:
            await message.reply_text("⚠️ لطفاً متن خوش‌آمدگویی را به صورت متنی بفرستید.")
            return
        await db.set_welcome_text(update.effective_user.id, message.text)
        user_data.pop("editing_welcome", None)
        await message.reply_text(WELCOME_SET_OK)
        return

    # حالت پیام همگانی (فقط ادمین)
    if user_data.get("broadcasting"):
        user_data.pop("broadcasting", None)
        await broadcast_to_all(update, context, message)
        return

    # دکمه‌های کیبورد دائمی پایین صفحه
    if message.text and message.text in BUTTON_ACTIONS:
        clear_states(context)
        await BUTTON_ACTIONS[message.text](update, context)
        return

    # پاسخ به پیام دریافتی
    if user_data.get("reply_to"):
        await deliver(update, context, user_data["reply_to"], is_reply=True)
        return

    # ارسال پیام به کاربر مقصد (از طریق لینک)
    if user_data.get("target_user_id"):
        await deliver(update, context, user_data["target_user_id"], is_reply=False)
        return

    await message.reply_text(ERR_NO_TARGET, parse_mode=ParseMode.HTML)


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
            ADMIN_MENU_TEXT, parse_mode=ParseMode.HTML, reply_markup=admin_keyboard()
        )
        return

    if data == "admin:stats":
        stats = await db.get_global_stats()
        await query.edit_message_text(
            ADMIN_STATS_TEXT.format(users=stats["users"], messages=stats["messages"]),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_keyboard(),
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
        await query.answer(BAN_OK)
        await handle_admin_callback(update, context, f"admin:user:{target_id}")
        return

    if data.startswith("admin:unban:"):
        target_id = int(data.split(":")[-1])
        await db.set_banned(target_id, False)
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


def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("❌ متغیر محیطی BOT_TOKEN تنظیم نشده است!")

    # سرور Healthcheck برای Render.com
    start_health_server(PORT)

    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(MessageHandler(filters.COMMAND, unknown_command))
    application.add_handler(CallbackQueryHandler(callback_handler))
    application.add_handler(
        MessageHandler(
            filters.TEXT
            | filters.PHOTO
            | filters.VOICE
            | filters.VIDEO
            | filters.AUDIO
            | filters.DOCUMENT
            | filters.STICKER
            | filters.VIDEO_NOTE,
            content_handler,
        )
    )

    logger.info("Bot is running...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
