
import asyncio
import logging
from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo

import requests
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from icalendar import Calendar

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from telegram.constants import ParseMode

from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)

# =========================================================
# НАСТРОЙКИ
# =========================================================

BOT_TOKEN = "8722482398:AAFcty5l1rK8y-LEDDGcuLgw-_zBN9dFTu0"

TIMEZONE = ZoneInfo("Asia/Tomsk")

SYNC_INTERVAL_HOURS = 6
NOTIFY_BEFORE_MINUTES = 10

GROUPS = {
    "713-1": "https://timetable.tusur.ru/faculties/fb/groups/713-1.ics",
    "713-2": "https://timetable.tusur.ru/faculties/fb/groups/713-2.ics",
    "723-1": "https://timetable.tusur.ru/faculties/fb/groups/723-1.ics",
    "723-2": "https://timetable.tusur.ru/faculties/fb/groups/723-2.ics",
    "733-1": "https://timetable.tusur.ru/faculties/fb/groups/733-1.ics",
    "743-1": "https://timetable.tusur.ru/faculties/fb/groups/743-1.ics",
    "743-2": "https://timetable.tusur.ru/faculties/fb/groups/743-2.ics",
    "763-1": "https://timetable.tusur.ru/faculties/fb/groups/763-1.ics",
}

# chat_id для уведомлений
CHAT_IDS = {
    "713-1": "",
    "713-2": "",
    "723-1": "",
    "723-2": "",
    "733-1": "",
    "743-1": "",
    "743-2": "",
    "763-1": "",
}

# =========================================================
# ЛОГИ
# =========================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("bot.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)

# =========================================================
# ХРАНИЛИЩЕ
# =========================================================

schedule_data = {}

last_sync = None

# =========================================================
# ИКОНКИ
# =========================================================

LESSON_ICONS = {
    "lecture": "📖",
    "practice": "💻",
    "lab": "🔬",
    "exam": "📋",
    "default": "📚"
}

# =========================================================
# ОПРЕДЕЛЕНИЕ ТИПА ПАРЫ
# =========================================================

def get_lesson_type(description: str):

    text = description.lower()

    if "лек" in text:
        return "lecture"

    if "лаб" in text:
        return "lab"

    if "практ" in text:
        return "practice"

    if "экз" in text:
        return "exam"

    return "default"

# =========================================================
# ЗАГРУЗКА РАСПИСАНИЯ
# =========================================================

def load_group_schedule(group: str, url: str):

    try:

        logger.info(f"[{group}] Загрузка расписания")

        response = requests.get(url, timeout=20)

        response.raise_for_status()

        calendar = Calendar.from_ical(response.content)

        lessons = []

        for component in calendar.walk():

            if component.name != "VEVENT":
                continue

            start = component.get("DTSTART").dt
            end = component.get("DTEND").dt

            if not isinstance(start, datetime):
                continue

            if start.tzinfo:
                start = start.astimezone(TIMEZONE)
                end = end.astimezone(TIMEZONE)
            else:
                start = start.replace(tzinfo=TIMEZONE)
                end = end.replace(tzinfo=TIMEZONE)

            lesson = {
                "summary": str(component.get("SUMMARY", "Без названия")),
                "location": str(component.get("LOCATION", "Не указано")),
                "description": str(component.get("DESCRIPTION", "")),
                "start": start,
                "end": end,
                "type": get_lesson_type(
                    str(component.get("DESCRIPTION", ""))
                )
            }

            lessons.append(lesson)

        lessons.sort(key=lambda x: x["start"])

        logger.info(f"[{group}] Загружено {len(lessons)} пар")

        return lessons

    except Exception as e:

        logger.error(f"[{group}] Ошибка загрузки: {e}")

        return []

# =========================================================
# ОБНОВЛЕНИЕ ВСЕГО РАСПИСАНИЯ
# =========================================================

def refresh_all_schedules():

    global last_sync

    logger.info("Обновление расписания")

    for group, url in GROUPS.items():

        schedule_data[group] = load_group_schedule(group, url)

    last_sync = datetime.now(TIMEZONE)

    logger.info("Расписание обновлено")

# =========================================================
# ФОРМАТИРОВАНИЕ
# =========================================================

def format_day(group: str, target_date: date):

    lessons = []

    for lesson in schedule_data.get(group, []):

        if lesson["start"].date() == target_date:
            lessons.append(lesson)

    text = (
        f"<b>🎓 Группа {group}</b>\n"
        f"📅 {target_date.strftime('%d.%m.%Y')}\n\n"
    )

    if not lessons:

        text += "🎉 Пар нет"

        return text

    for lesson in lessons:

        icon = LESSON_ICONS.get(
            lesson["type"],
            "📚"
        )

        text += (
            f"{icon} <b>{lesson['summary']}</b>\n"
            f"🕐 {lesson['start'].strftime('%H:%M')} - "
            f"{lesson['end'].strftime('%H:%M')}\n"
            f"📍 {lesson['location']}\n\n"
        )

    return text

# =========================================================
# СЛЕДУЮЩАЯ ПАРА
# =========================================================

def format_next(group: str):

    now = datetime.now(TIMEZONE)

    future_lessons = []

    for lesson in schedule_data.get(group, []):

        if lesson["start"] > now:
            future_lessons.append(lesson)

    if not future_lessons:

        return (
            f"<b>🎓 {group}</b>\n\n"
            f"Пар больше нет"
        )

    lesson = future_lessons[0]

    minutes = int(
        (lesson["start"] - now).total_seconds() // 60
    )

    icon = LESSON_ICONS.get(
        lesson["type"],
        "📚"
    )

    return (
        f"<b>🎓 Следующая пара — {group}</b>\n\n"
        f"{icon} <b>{lesson['summary']}</b>\n"
        f"🕐 {lesson['start'].strftime('%d.%m %H:%M')}\n"
        f"📍 {lesson['location']}\n"
        f"⏱ Через {minutes} мин"
    )

# =========================================================
# КЛАВИАТУРЫ
# =========================================================

def main_keyboard():

    return InlineKeyboardMarkup([

        [
            InlineKeyboardButton(
                "📅 Сегодня",
                callback_data="today"
            ),

            InlineKeyboardButton(
                "📅 Завтра",
                callback_data="tomorrow"
            ),
        ],

        [
            InlineKeyboardButton(
                "👥 Группы",
                callback_data="groups"
            ),
        ],

        [
            InlineKeyboardButton(
                "🔄 Обновить",
                callback_data="sync"
            ),
        ]
    ])

def groups_keyboard():

    rows = []

    current = []

    for group in GROUPS:

        current.append(

            InlineKeyboardButton(
                group,
                callback_data=f"group:{group}"
            )
        )

        if len(current) == 2:

            rows.append(current)

            current = []

    if current:
        rows.append(current)

    rows.append([

        InlineKeyboardButton(
            "🏠 Меню",
            callback_data="menu"
        )
    ])

    return InlineKeyboardMarkup(rows)

def group_keyboard(group: str):

    return InlineKeyboardMarkup([

        [
            InlineKeyboardButton(
                "📅 Сегодня",
                callback_data=f"g_today:{group}"
            ),

            InlineKeyboardButton(
                "📅 Завтра",
                callback_data=f"g_tomorrow:{group}"
            ),
        ],

        [
            InlineKeyboardButton(
                "⏭ Следующая пара",
                callback_data=f"next:{group}"
            ),
        ],

        [
            InlineKeyboardButton(
                "◀ Назад",
                callback_data="groups"
            ),
        ]
    ])

# =========================================================
# /start
# =========================================================

async def start(update: Update,
                context: ContextTypes.DEFAULT_TYPE):

    text = (
        "<b>🎓 ТУСУР — Расписание ФБ</b>\n\n"
        "Бот успешно запущен"
    )

    await update.message.reply_text(
        text=text,
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard()
    )

# =========================================================
# /id
# =========================================================

async def my_id(update: Update,
                context: ContextTypes.DEFAULT_TYPE):

    chat_id = update.effective_chat.id

    await update.message.reply_text(
        f"<b>Твой chat_id:</b>\n<code>{chat_id}</code>",
        parse_mode=ParseMode.HTML
    )

# =========================================================
# CALLBACKS
# =========================================================

async def callback_handler(update: Update,
                           context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query

    await query.answer()

    data = query.data

    try:

        # ============================================
        # МЕНЮ
        # ============================================

        if data == "menu":

            await query.edit_message_text(
                "<b>🎓 Главное меню</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=main_keyboard()
            )

        # ============================================
        # ГРУППЫ
        # ============================================

        elif data == "groups":

            await query.edit_message_text(
                "<b>👥 Выбери группу</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=groups_keyboard()
            )

        # ============================================
        # СЕГОДНЯ
        # ============================================

        elif data == "today":

            text = "<b>📅 Сегодня</b>\n\n"

            for group in GROUPS:

                text += format_day(
                    group,
                    date.today()
                )

                text += "\n\n"

            await query.edit_message_text(
                text=text[:4096],
                parse_mode=ParseMode.HTML,
                reply_markup=main_keyboard()
            )

        # ============================================
        # ЗАВТРА
        # ============================================

        elif data == "tomorrow":

            target = date.today() + timedelta(days=1)

            text = "<b>📅 Завтра</b>\n\n"

            for group in GROUPS:

                text += format_day(
                    group,
                    target
                )

                text += "\n\n"

            await query.edit_message_text(
                text=text[:4096],
                parse_mode=ParseMode.HTML,
                reply_markup=main_keyboard()
            )

        # ============================================
        # ОБНОВИТЬ
        # ============================================

        elif data == "sync":

            await query.edit_message_text(
                "🔄 Обновление расписания..."
            )

            loop = asyncio.get_running_loop()

            await loop.run_in_executor(
                None,
                refresh_all_schedules
            )

            await query.edit_message_text(
                "✅ Расписание обновлено",
                reply_markup=main_keyboard()
            )

        # ============================================
        # ГРУППА
        # ============================================

        elif data.startswith("group:"):

            group = data.split(":")[1]

            await query.edit_message_text(
                text=f"<b>🎓 Группа {group}</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=group_keyboard(group)
            )

        # ============================================
        # ГРУППА СЕГОДНЯ
        # ============================================

        elif data.startswith("g_today:"):

            group = data.split(":")[1]

            await query.edit_message_text(
                text=format_day(
                    group,
                    date.today()
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=group_keyboard(group)
            )

        # ============================================
        # ГРУППА ЗАВТРА
        # ============================================

        elif data.startswith("g_tomorrow:"):

            group = data.split(":")[1]

            await query.edit_message_text(
                text=format_day(
                    group,
                    date.today() + timedelta(days=1)
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=group_keyboard(group)
            )

        # ============================================
        # NEXT
        # ============================================

        elif data.startswith("next:"):

            group = data.split(":")[1]

            await query.edit_message_text(
                text=format_next(group),
                parse_mode=ParseMode.HTML,
                reply_markup=group_keyboard(group)
            )

    except Exception as e:

        logger.error(f"Ошибка callback: {e}")

# =========================================================
# УВЕДОМЛЕНИЯ
# =========================================================

async def check_notifications(application: Application):

    now = datetime.now(TIMEZONE)

    for group, lessons in schedule_data.items():

        chat_id = CHAT_IDS.get(group)

        if not chat_id:
            continue

        for lesson in lessons:

            diff = (
                lesson["start"] - now
            ).total_seconds()

            if (
                NOTIFY_BEFORE_MINUTES * 60 - 30
                <= diff
                <= NOTIFY_BEFORE_MINUTES * 60 + 30
            ):

                try:

                    await application.bot.send_message(
                        chat_id=chat_id,

                        text=(
                            f"<b>🔔 Скоро пара</b>\n\n"
                            f"🎓 {group}\n"
                            f"📚 {lesson['summary']}\n"
                            f"🕐 {lesson['start'].strftime('%H:%M')}\n"
                            f"📍 {lesson['location']}"
                        ),

                        parse_mode=ParseMode.HTML
                    )

                    logger.info(
                        f"Уведомление отправлено: {group}"
                    )

                except Exception as e:

                    logger.error(
                        f"Ошибка уведомления: {e}"
                    )

# =========================================================
# SCHEDULER
# =========================================================

def setup_scheduler(application: Application):

    scheduler = AsyncIOScheduler(
        timezone=TIMEZONE
    )

    scheduler.add_job(
        refresh_all_schedules,
        trigger="interval",
        hours=SYNC_INTERVAL_HOURS
    )

    scheduler.add_job(
        lambda: asyncio.create_task(
            check_notifications(application)
        ),
        trigger="interval",
        seconds=60
    )

    scheduler.start()

    logger.info("Scheduler started")

# =========================================================
# MAIN
# =========================================================

def main():

    logger.info("Запуск бота")

    refresh_all_schedules()

    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .build()
    )

    application.add_handler(
        CommandHandler("start", start)
    )

    application.add_handler(
        CommandHandler("id", my_id)
    )

    application.add_handler(
        CallbackQueryHandler(callback_handler)
    )

    setup_scheduler(application)

    logger.info("Бот запущен")

    application.run_polling(
        drop_pending_updates=True,
        allowed_updates=Update.ALL_TYPES
    )

if __name__ == "__main__":
    main()

