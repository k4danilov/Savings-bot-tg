from __future__ import annotations

import asyncio
import json
import logging
from contextlib import suppress
from datetime import date, datetime
from calendar import monthrange
from pathlib import Path
import random

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from config import load_settings
from database import Database
from handlers import router


async def on_startup(bot: Bot, db: Database) -> None:
    db.init()
    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Приветствие и помощь"),
            BotCommand(command="newgoal", description="Создать цель"),
            BotCommand(command="mygoals", description="Мои цели"),
            BotCommand(command="stats", description="Статистика по цели"),
            BotCommand(command="share", description="Поделиться целью"),
            BotCommand(command="plan", description="Назначить суммы участникам"),
            BotCommand(command="period", description="Период плана платежей"),
            BotCommand(command="calendar", description="Календарь платежей"),
            BotCommand(command="withdraw", description="Снять деньги"),
            BotCommand(command="tiptest", description="Тест рассылки советов"),
        ]
    )


async def monthly_reminder_worker(bot: Bot, db: Database) -> None:
    while True:
        today = date.today()
        year, month = today.year, today.month
        is_first_day = today.day == 1
        is_last_day = today.day == monthrange(year, month)[1]
        for row in db.list_plan_participants():
            row_data = dict(row)
            goal_id = int(row_data["goal_id"])
            user_id = int(row_data["user_id"])
            plan_year = row_data.get("plan_start_year")
            plan_month = row_data.get("plan_start_month")
            plan_duration = row_data.get("plan_duration_months")
            if plan_year and plan_month:
                if (year, month) < (int(plan_year), int(plan_month)):
                    continue
                if plan_duration:
                    start_index = int(plan_year) * 12 + (int(plan_month) - 1)
                    current_index = year * 12 + (month - 1)
                    if current_index >= start_index + int(plan_duration):
                        continue

            if is_first_day and not db.is_monthly_reminder_sent(goal_id, user_id, year, month):
                amount = int(row_data["monthly_amount"])
                text = (
                    f"📅 Новый месяц — пора внести взнос!\n"
                    f"Цель: {row_data['goal_title']}\n"
                    f"Сумма: {amount} {row_data['currency']}"
                )
                with suppress(Exception):
                    await bot.send_message(int(row_data["telegram_id"]), text)
                    db.mark_monthly_reminder_sent(goal_id, user_id, year, month)

            if is_last_day and not db.is_monthly_report_sent(goal_id, user_id, year, month):
                paid_map = db.get_contributions_for_month(goal_id, year, month)
                paid = int(paid_map.get(user_id, 0))
                required = int(row_data["monthly_amount"])
                if paid >= required:
                    status = "✅ План месяца выполнен."
                else:
                    left = required - paid
                    status = f"❗ План месяца не выполнен. Осталось: {left} {row_data['currency']}"
                report_text = (
                    f"📊 Итоги месяца по цели «{row_data['goal_title']}»\n"
                    f"Внесено: {paid} {row_data['currency']} из {required} {row_data['currency']}\n"
                    f"{status}"
                )
                with suppress(Exception):
                    await bot.send_message(int(row_data["telegram_id"]), report_text)
                    db.mark_monthly_report_sent(goal_id, user_id, year, month)
        await asyncio.sleep(24 * 60 * 60)


def load_tips(path: str = "tips.JSON") -> list[str]:
    file_path = Path(path)
    if not file_path.exists():
        return []
    data = json.loads(file_path.read_text(encoding="utf-8"))
    tips = data.get("tips", [])
    return [str(tip).strip() for tip in tips if str(tip).strip()]


def goal_tip_time(goal_id: int) -> tuple[int, int]:
    hour = (goal_id * 7) % 24
    minute = (goal_id * 13) % 60
    return hour, minute


async def daily_local_tip_worker(bot: Bot, db: Database, tips: list[str]) -> None:
    if not tips:
        logging.getLogger(__name__).warning("tips.JSON empty or missing; tips disabled.")
        return
    while True:
        now = datetime.now()
        date_str = now.date().isoformat()
        for goal_id in db.list_goal_ids():
            if db.is_tip_sent_today(goal_id, date_str):
                continue
            hour, minute = goal_tip_time(goal_id)
            if now.hour * 60 + now.minute < hour * 60 + minute:
                continue
            sent_indices = db.get_sent_tip_indices(goal_id)
            if len(sent_indices) >= len(tips):
                db.clear_tip_history(goal_id)
                sent_indices = set()
            available = [i for i in range(len(tips)) if i not in sent_indices]
            if not available:
                continue
            tip_index = random.choice(available)
            tip_text = tips[tip_index]
            text = f"💡 Совет дня:\n{tip_text}"
            sent_any = False
            for participant in db.list_goal_participants(goal_id):
                with suppress(Exception):
                    await bot.send_message(int(participant["telegram_id"]), text)
                    sent_any = True
            if sent_any:
                db.mark_tip_sent(goal_id, tip_index)
                db.mark_tip_sent_today(goal_id, date_str)
        await asyncio.sleep(60)

async def main() -> None:
    settings = load_settings()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    db = Database(settings.db_path)
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp["db"] = db
    tips = load_tips()
    dp["tips"] = tips
    dp.include_router(router)

    await on_startup(bot, db)
    reminder_task = asyncio.create_task(monthly_reminder_worker(bot, db))
    tips_task = asyncio.create_task(daily_local_tip_worker(bot, db, tips))
    try:
        await dp.start_polling(bot)
    finally:
        reminder_task.cancel()
        tips_task.cancel()
        with suppress(asyncio.CancelledError):
            await reminder_task
            await tips_task
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())

