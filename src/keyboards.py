"""کیبوردهای ربات (Reply و Inline)"""
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

# متن دکمه‌های کیبورد دائمی پایین صفحه
BTN_MY_LINK = "🔗 لینک ناشناس من"
BTN_SETTINGS = "⚙️ تنظیمات"
BTN_STATS = "📊 آمار من"
BTN_SUPPORT = "💬 ارتباط با پشتیبان"
BTN_HELP = "❓ راهنما"
BTN_ADMIN = "🛡 پنل مدیریت"


def main_keyboard(is_admin: bool) -> ReplyKeyboardMarkup:
    """کیبورد دائمی پایین صفحه (دکمه پنل مدیریت فقط برای ادمین‌ها)"""
    buttons = [
        [KeyboardButton(BTN_MY_LINK), KeyboardButton(BTN_SETTINGS)],
        [KeyboardButton(BTN_STATS), KeyboardButton(BTN_SUPPORT)],
        [KeyboardButton(BTN_HELP)],
    ]
    if is_admin:
        buttons.append([KeyboardButton(BTN_ADMIN)])
    return ReplyKeyboardMarkup(
        buttons, resize_keyboard=True, one_time_keyboard=False
    )


def cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("❌ انصراف", callback_data="cancel")]]
    )


def link_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 ریست لینک", callback_data="link:reset")],
        [InlineKeyboardButton("🏠 بازگشت", callback_data="back:main")],
    ])


def confirm_reset_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ بله، ریست کن", callback_data="link:reset_confirm")],
        [InlineKeyboardButton("❌ انصراف", callback_data="back:main")],
    ])


def settings_keyboard(is_receiving: bool, has_welcome: bool) -> InlineKeyboardMarkup:
    receive_text = "📥 دریافت پیام: روشن 🟢" if is_receiving else "📥 دریافت پیام: خاموش 🔴"
    rows = [
        [InlineKeyboardButton(receive_text, callback_data="settings:toggle")],
        [InlineKeyboardButton("✍️ متن خوش‌آمدگویی", callback_data="settings:welcome")],
    ]
    if has_welcome:
        rows.append([InlineKeyboardButton("🗑 حذف متن خوش‌آمدگویی", callback_data="settings:welcome_del")])
    rows.append([InlineKeyboardButton("🚫 رفع مسدودیت همه", callback_data="settings:unblock_all")])
    rows.append([InlineKeyboardButton("🏠 بازگشت", callback_data="back:main")])
    return InlineKeyboardMarkup(rows)


def confirm_unblock_all_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ بله، رفع مسدودیت کن", callback_data="settings:unblock_all_confirm")],
        [InlineKeyboardButton("❌ انصراف", callback_data="back:main")],
    ])


def message_actions_keyboard(sender_id: int, show_profile: bool) -> InlineKeyboardMarkup:
    """دکمه‌های شیشه‌ای زیر هر پیام دریافتی"""
    rows = [
        [InlineKeyboardButton("↩️ پاسخ به این پیام", callback_data=f"reply:{sender_id}")],
        [InlineKeyboardButton("🚫 مسدود کردن فرستنده", callback_data=f"block:{sender_id}")],
    ]
    if show_profile:
        rows.append([InlineKeyboardButton("🔍 مشخصات کامل فرستنده", callback_data=f"profile:{sender_id}")])
    return InlineKeyboardMarkup(rows)


def confirm_block_keyboard(sender_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ بله، مسدود کن", callback_data=f"block_confirm:{sender_id}")],
        [InlineKeyboardButton("❌ انصراف", callback_data="cancel")],
    ])


def report_user_action_keyboard(user_id: int) -> InlineKeyboardMarkup:
    """دکمه شیشه‌ای زیر گزارش‌ها برای مدیریت سریع دسترسی کاربر"""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⚙️ مدیریت و تغییر دسترسی این کاربر", callback_data=f"admin:user:{user_id}")],
    ])


def support_admin_keyboard(user_id: int) -> InlineKeyboardMarkup:
    """دکمه‌های شیشه‌ای زیر پیام‌های پشتیبانی برای ادمین‌ها"""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("↩️ پاسخ به این پیام کاربر", callback_data=f"support:reply:{user_id}")],
        [InlineKeyboardButton("⚙️ مدیریت و دسترسی کاربر", callback_data=f"admin:user:{user_id}")],
    ])


def admin_keyboard(reporting_enabled: bool = False) -> InlineKeyboardMarkup:
    reporting_text = "📡 گزارش‌گیری: روشن 🟢" if reporting_enabled else "📡 گزارش‌گیری: خاموش 🔴"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 آمار کلی", callback_data="admin:stats")],
        [InlineKeyboardButton("👥 لیست کاربران", callback_data="admin:users:0")],
        [InlineKeyboardButton("🔍 مدیریت کاربر با آیدی عددی", callback_data="admin:find_user")],
        [InlineKeyboardButton("📦 دریافت فایل بک‌آپ (پشتیبان)", callback_data="admin:backup_export")],
        [InlineKeyboardButton(reporting_text, callback_data="admin:reporting")],
        [InlineKeyboardButton("📢 پیام همگانی", callback_data="admin:broadcast")],
        [InlineKeyboardButton("🏠 بازگشت", callback_data="back:main")],
    ])


def confirm_restore_keyboard() -> InlineKeyboardMarkup:
    """کیبورد تأیید بازیابی دیتابیس از فایل بک‌آپ"""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ بله، بازیابی کن", callback_data="admin:backup_restore_confirm")],
        [InlineKeyboardButton("❌ انصراف", callback_data="cancel")],
    ])


def admin_users_keyboard(users: list, page: int, total_pages: int) -> InlineKeyboardMarkup:
    rows = []
    for u in users:
        badge = {0: "⚪", 1: "👁", 2: "🔍"}.get(u["permission_level"], "⚪")
        if u["is_banned"]:
            badge = "🚫"
        name = u["first_name"] or "بدون نام"
        if u["username"]:
            name += f" (@{u['username']})"
        rows.append([InlineKeyboardButton(f"{badge} {name}"[:60], callback_data=f"admin:user:{u['user_id']}")])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("⬅️ قبلی", callback_data=f"admin:users:{page - 1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("➡️ بعدی", callback_data=f"admin:users:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton("🔙 بازگشت به پنل", callback_data="admin:menu")])
    return InlineKeyboardMarkup(rows)


def admin_user_keyboard(user_id: int, is_banned: bool) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton("👁 اعطای دسترسی سطح ۱ (مشاهده هویت)", callback_data=f"admin:perm:1:{user_id}")],
        [InlineKeyboardButton("🔍 اعطای دسترسی پیشرفته (سطح ۲)", callback_data=f"admin:perm:2:{user_id}")],
        [InlineKeyboardButton("❌ لغو دسترسی", callback_data=f"admin:perm:0:{user_id}")],
    ]
    if is_banned:
        rows.append([InlineKeyboardButton("✅ رفع مسدودیت کاربر", callback_data=f"admin:unban:{user_id}")])
    else:
        rows.append([InlineKeyboardButton("🚫 مسدود کردن کاربر", callback_data=f"admin:ban:{user_id}")])
    rows.append([InlineKeyboardButton("🔙 بازگشت به لیست", callback_data="admin:users:0")])
    return InlineKeyboardMarkup(rows)


def back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🏠 بازگشت", callback_data="back:main")],
    ])
