from __future__ import annotations

import random

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from database import Database, Goal
from keyboards import goal_actions_keyboard, goal_picker_keyboard, participants_keyboard, reset_confirm_keyboard
from utils import format_amount, progress_bar, progress_percent, progress_text, username_or_id

from math import ceil
from datetime import date

router = Router()


class GoalCreate(StatesGroup):
    title = State()
    target = State()
    currency = State()


class ContributionAdd(StatesGroup):
    amount = State()


class PlanSet(StatesGroup):
    amount = State()


class WithdrawalAdd(StatesGroup):
    amount = State()


class PlanPeriod(StatesGroup):
    start = State()
    duration = State()


def _parse_amount(text: str | None) -> int | None:
    if not text:
        return None
    cleaned = text.replace(" ", "").strip()
    if not cleaned.isdigit():
        return None
    value = int(cleaned)
    return value if value > 0 else None


def _parse_start_month(text: str | None) -> tuple[int, int] | None:
    if not text:
        return None
    cleaned = text.strip().replace("/", "-").replace(".", "-")
    parts = cleaned.split("-")
    if len(parts) != 2:
        return None
    if len(parts[0]) == 4:
        year = int(parts[0])
        month = int(parts[1])
    else:
        month = int(parts[0])
        year = int(parts[1])
    if month < 1 or month > 12 or year < 2000 or year > 2100:
        return None
    return year, month


def _parse_duration(text: str | None) -> int | None:
    if not text:
        return None
    cleaned = text.strip().lower().replace(" ", "")
    if cleaned.endswith("м"):
        value = cleaned[:-1]
        return int(value) if value.isdigit() else None
    if cleaned.endswith("г"):
        value = cleaned[:-1]
        return int(value) * 12 if value.isdigit() else None
    return int(cleaned) if cleaned.isdigit() else None


def _goal_card(db: Database, goal: Goal) -> str:
    total_monthly = db.get_goal_monthly_total(goal.id)
    if goal.plan_duration_months and total_monthly > 0:
        progress_target = total_monthly * goal.plan_duration_months
    else:
        progress_target = goal.target_amount
    progress = progress_text(goal.current_amount, progress_target)
    bar = progress_bar(progress_percent(goal.current_amount, progress_target))
    shared = "да" if goal.is_shared else "нет"
    return (
        f"🎯 {goal.title}\n"
        f"Накоплено: {format_amount(goal.current_amount, goal.currency)} / "
        f"{format_amount(progress_target, goal.currency)} {bar} ({progress})\n"
        f"Совместная: {shared}"
    )


async def _send_goal_stats(message: Message, db: Database, goal: Goal) -> None:
    progress = progress_text(goal.current_amount, goal.target_amount)
    lines = [
        f"📊 {goal.title}",
        f"Всего накоплено: {format_amount(goal.current_amount, goal.currency)}",
        f"Прогресс: {progress}",
        "",
        "Вклады участников:",
    ]
    rows = list(db.get_contributions_summary(goal.id))
    if not rows:
        lines.append("Пока нет взносов.")
    else:
        for row in rows:
            label = username_or_id(row["username"], row["telegram_id"])
            lines.append(f"• {label}: {format_amount(int(row['total']), goal.currency)}")
    await message.answer("\n".join(lines))


def _month_label(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def _month_index(year: int, month: int) -> int:
    return year * 12 + (month - 1)


def _build_schedule(
    goal: Goal,
    participants: list[dict[str, object]],
    paid_this_month: dict[int, int],
    year: int,
    month: int,
    duration_months: int | None,
) -> str:
    total_monthly = sum(int(p["monthly_amount"] or 0) for p in participants)
    if total_monthly <= 0:
        return "План не задан: укажите ежемесячные суммы участников."
    remaining = max(0, goal.target_amount - goal.current_amount)
    months_needed = max(1, ceil(remaining / total_monthly))
    months_total = duration_months or months_needed
    planned_total = total_monthly * months_total
    lines = [
        "🗓 Календарь платежей (раз в месяц)",
        f"Планируемый суммарный доход: {format_amount(planned_total, goal.currency)}",
        f"Суммарно в месяц: {format_amount(total_monthly, goal.currency)}",
        f"Нужно месяцев: {months_needed}",
    ]
    lines.append(f"Старт: {_month_label(year, month)}")
    if duration_months:
        lines.append(f"Период плана: {months_total} мес")
    lines += ["", "Назначения участников:"]
    current_month_total = 0
    for participant in participants:
        label = str(participant["label"])
        amount = int(participant["monthly_amount"] or 0)
        user_id = int(participant["user_id"])
        paid = int(paid_this_month.get(user_id, 0))
        left = max(0, amount - paid)
        current_month_total += left
        if left == 0 and amount > 0:
            status = "✅ на этот месяц закрыто"
        elif amount == 0:
            status = "— назначение не задано"
        else:
            status = f"осталось {format_amount(left, goal.currency)}"
        lines.append(
            f"• {label}: {format_amount(amount, goal.currency)} / мес — {status}"
        )
    lines.append("")
    lines.append("Календарь:")
    limit = 12
    for idx in range(min(months_total, limit)):
        if idx == 0:
            month_total = current_month_total
        else:
            month_total = total_monthly
        lines.append(f"{_month_label(year, month)}: {format_amount(month_total, goal.currency)}")
        month += 1
        if month > 12:
            month = 1
            year += 1
    if months_total > limit:
        lines.append(f"... и еще {months_total - limit} мес.")
    return "\n".join(lines)


@router.message(Command("start"))
async def cmd_start(message: Message, command: CommandObject, db: Database) -> None:
    db.get_or_create_user(message.from_user.id, message.from_user.username)
    if command.args and command.args.startswith("join_"):
        token = command.args.replace("join_", "", 1).strip()
        goal = db.get_goal_by_share_token(token)
        if not goal:
            await message.answer("Токен приглашения не найден.")
            return
        db.add_participant(message.from_user.id, goal.id, role="member")
        await message.answer(
            "Вы присоединились к цели:\n"
            f"{_goal_card(db, goal)}"
        )
        return
    await message.answer(
        "Привет! Я помогу вести совместные накопления.\n\n"
        "Команды:\n"
        "• /newgoal — создать цель\n"
        "• /mygoals — мои цели\n"
        "• /stats — статистика по цели\n"
        "• /share — поделиться целью\n"
        "• /plan — назначить суммы участникам\n"
        "• /period — период плана платежей\n"
        "• /calendar — календарь платежей\n"
        "• /withdraw — снять деньги"
    )


@router.message(Command("newgoal"))
async def cmd_newgoal(message: Message, state: FSMContext) -> None:
    await state.set_state(GoalCreate.title)
    await message.answer("Введите название цели:")


@router.message(GoalCreate.title)
async def newgoal_title(message: Message, state: FSMContext) -> None:
    title = (message.text or "").strip()
    if not title:
        await message.answer("Название не может быть пустым. Попробуйте еще раз.")
        return
    await state.update_data(title=title)
    await state.set_state(GoalCreate.target)
    await message.answer("Введите целевую сумму (число):")


@router.message(GoalCreate.target)
async def newgoal_target(message: Message, state: FSMContext) -> None:
    amount = _parse_amount(message.text)
    if not amount:
        await message.answer("Введите корректную сумму больше 0.")
        return
    await state.update_data(target_amount=amount)
    await state.set_state(GoalCreate.currency)
    await message.answer("Введите валюту (например RUB) или /skip для RUB:")


@router.message(GoalCreate.currency)
async def newgoal_currency(message: Message, state: FSMContext, db: Database) -> None:
    currency = (message.text or "").strip().upper()
    if currency == "/SKIP" or not currency:
        currency = "RUB"
    data = await state.get_data()
    goal = db.create_goal(
        owner_telegram_id=message.from_user.id,
        title=str(data["title"]),
        target_amount=int(data["target_amount"]),
        currency=currency,
    )
    await state.clear()
    await message.answer(
        "Цель создана!\n"
        f"{_goal_card(db, goal)}"
    )


@router.message(Command("mygoals"))
async def cmd_mygoals(message: Message, db: Database) -> None:
    goals = db.list_goals_for_user(message.from_user.id)
    if not goals:
        await message.answer("У вас пока нет целей. Создайте первую через /newgoal.")
        return
    for goal in goals:
        await message.answer(_goal_card(db, goal), reply_markup=goal_actions_keyboard(goal.id))


@router.message(Command("share"))
async def cmd_share(message: Message, db: Database) -> None:
    goals = db.list_goals_for_user(message.from_user.id)
    if not goals:
        await message.answer("Сначала создайте цель через /newgoal.")
        return
    if len(goals) == 1:
        await _send_share_link(message, db, goals[0])
        return
    await message.answer("Выберите цель для приглашения:", reply_markup=goal_picker_keyboard(goals, "share"))


@router.message(Command("stats"))
async def cmd_stats(message: Message, db: Database) -> None:
    goals = db.list_goals_for_user(message.from_user.id)
    if not goals:
        await message.answer("Сначала создайте цель через /newgoal.")
        return
    if len(goals) == 1:
        await _send_goal_stats(message, db, goals[0])
        return
    await message.answer("Выберите цель для статистики:", reply_markup=goal_picker_keyboard(goals, "stats"))


@router.message(Command("plan"))
async def cmd_plan(message: Message, db: Database) -> None:
    goals = db.list_goals_for_user(message.from_user.id)
    if not goals:
        await message.answer("Сначала создайте цель через /newgoal.")
        return
    if len(goals) == 1:
        await _show_plan_menu(message, db, goals[0])
        return
    await message.answer("Выберите цель для назначения:", reply_markup=goal_picker_keyboard(goals, "plan"))


@router.message(Command("calendar"))
async def cmd_calendar(message: Message, db: Database) -> None:
    goals = db.list_goals_for_user(message.from_user.id)
    if not goals:
        await message.answer("Сначала создайте цель через /newgoal.")
        return
    if len(goals) == 1:
        await _send_calendar(message, db, goals[0])
        return
    await message.answer("Выберите цель для календаря:", reply_markup=goal_picker_keyboard(goals, "calendar"))


@router.message(Command("period"))
async def cmd_period(message: Message, db: Database, state: FSMContext) -> None:
    goals = db.list_goals_for_user(message.from_user.id)
    if not goals:
        await message.answer("Сначала создайте цель через /newgoal.")
        return
    if len(goals) == 1:
        await _start_plan_period(message, state, goals[0])
        return
    await message.answer("Выберите цель для периода:", reply_markup=goal_picker_keyboard(goals, "period"))


@router.message(Command("withdraw"))
async def cmd_withdraw(message: Message, db: Database, state: FSMContext) -> None:
    goals = db.list_goals_for_user(message.from_user.id)
    if not goals:
        await message.answer("Сначала создайте цель через /newgoal.")
        return
    if len(goals) == 1:
        await state.set_state(WithdrawalAdd.amount)
        await state.update_data(goal_id=goals[0].id)
        await message.answer("Введите сумму списания:")
        return
    await message.answer("Выберите цель для списания:", reply_markup=goal_picker_keyboard(goals, "withdraw"))


@router.message(Command("tiptest"))
async def cmd_tiptest(message: Message, db: Database, tips: list[str]) -> None:
    if not tips:
        await message.answer("Файл tips.JSON не найден или пуст.")
        return
    goals = db.list_goals_for_user(message.from_user.id)
    if not goals:
        await message.answer("У вас нет целей для тестовой рассылки.")
        return
    tip_text = random.choice(tips)
    text = f"🧪 Тестовая рассылка совета:\n{tip_text}"
    sent = 0
    for goal in goals:
        for participant in db.list_goal_participants(goal.id):
            try:
                await message.bot.send_message(int(participant["telegram_id"]), text)
                sent += 1
            except Exception:
                continue
    await message.answer(f"Готово. Отправлено сообщений: {sent}.")


@router.callback_query(F.data.startswith("goal_action:"))
async def goal_action(callback: CallbackQuery, db: Database, state: FSMContext, bot: Bot) -> None:
    parts = callback.data.split(":")
    if len(parts) != 3:
        await callback.answer("Некорректная команда.", show_alert=True)
        return
    goal_id = int(parts[1])
    action = parts[2]
    goal = db.get_goal(goal_id)
    if not goal:
        await callback.answer("Цель не найдена.", show_alert=True)
        return
    if not db.is_participant(callback.from_user.id, goal_id):
        await callback.answer("У вас нет доступа к этой цели.", show_alert=True)
        return

    if action == "add":
        await state.set_state(ContributionAdd.amount)
        await state.update_data(goal_id=goal_id)
        await callback.message.answer("Введите сумму взноса:")
        await callback.answer()
        return
    if action == "withdraw":
        await state.set_state(WithdrawalAdd.amount)
        await state.update_data(goal_id=goal_id)
        await callback.message.answer("Введите сумму списания:")
        await callback.answer()
        return
    if action == "stats":
        await _send_goal_stats(callback.message, db, goal)
        await callback.answer()
        return
    if action == "share":
        await _send_share_link(callback.message, db, goal, bot=bot)
        await callback.answer()
        return
    if action == "reset_stats":
        await callback.message.answer(
            "Подтвердите сброс статистики по цели. "
            "Все вклады и прогресс будут обнулены, но их можно восстановить.",
            reply_markup=reset_confirm_keyboard(goal.id),
        )
        await callback.answer()
        return
    if action == "reset_confirm":
        db.reset_goal_stats(goal.id)
        await callback.message.answer(
            "Статистика очищена. Можно восстановить через «Восстановить статистику»."
        )
        await callback.answer()
        return
    if action == "reset_cancel":
        await callback.message.answer("Сброс отменен.")
        await callback.answer()
        return
    if action == "restore_stats":
        restored = db.restore_goal_stats(goal.id)
        if restored:
            await callback.message.answer("Статистика восстановлена.")
        else:
            await callback.message.answer("Нет сохраненной статистики для восстановления.")
        await callback.answer()
        return
    if action == "plan":
        await _show_plan_menu(callback.message, db, goal)
        await callback.answer()
        return
    if action == "calendar":
        await _send_calendar(callback.message, db, goal)
        await callback.answer()
        return
    if action == "period":
        await _start_plan_period(callback.message, state, goal)
        await callback.answer()
        return

    await callback.answer("Неизвестное действие.", show_alert=True)


@router.callback_query(F.data.startswith("goal_plan:"))
async def goal_plan_select(callback: CallbackQuery, db: Database, state: FSMContext) -> None:
    parts = callback.data.split(":")
    if len(parts) != 3:
        await callback.answer("Некорректная команда.", show_alert=True)
        return
    goal_id = int(parts[1])
    user_id = int(parts[2])
    participant = db.get_participant(goal_id, user_id)
    if not participant:
        await callback.answer("Участник не найден.", show_alert=True)
        return
    await state.set_state(PlanSet.amount)
    await state.update_data(goal_id=goal_id, user_id=user_id)
    label = username_or_id(participant["username"], participant["telegram_id"])
    await callback.message.answer(f"Введите сумму в месяц для {label}:")
    await callback.answer()


@router.message(ContributionAdd.amount)
async def add_contribution_amount(message: Message, state: FSMContext, db: Database) -> None:
    data = await state.get_data()
    goal_id = data.get("goal_id")
    if not goal_id:
        await state.clear()
        await message.answer("Не удалось определить цель. Попробуйте снова.")
        return
    amount = _parse_amount(message.text)
    if not amount:
        await message.answer("Введите корректную сумму больше 0.")
        return
    if not db.is_participant(message.from_user.id, int(goal_id)):
        await state.clear()
        await message.answer("Вы не участвуете в этой цели.")
        return
    db.add_contribution(message.from_user.id, int(goal_id), amount, comment=None)
    goal = db.get_goal(int(goal_id))
    await state.clear()
    if not goal:
        return
    progress = progress_percent(goal.current_amount, goal.target_amount)
    contributors_label = username_or_id(message.from_user.username, message.from_user.id)
    participants_rows = list(db.list_goal_participants(goal.id))
    today = date.today()
    paid_this_month = db.get_contributions_for_month(goal.id, today.year, today.month)
    user_row = db.get_user_by_telegram_id(message.from_user.id)
    user_monthly = 0
    for row in participants_rows:
        if int(row["telegram_id"]) == message.from_user.id:
            user_monthly = int(row["monthly_amount"] or 0)
            break
    paid_by_user = int(paid_this_month.get(int(user_row["id"]), 0)) if user_monthly and user_row else 0
    left = max(0, user_monthly - paid_by_user)
    if user_monthly <= 0:
        plan_status = "План на месяц не задан."
    elif left == 0:
        plan_status = "✅ План на месяц выполнен."
    else:
        plan_status = f"Осталось довнести в этом месяце: {format_amount(left, goal.currency)}"
    bar = progress_bar(progress_percent(goal.current_amount, goal.target_amount))
    notify_text = (
        f"🔔 Новый взнос в «{goal.title}»!\n"
        f"Участник: {contributors_label}\n"
        f"Сумма: {format_amount(amount, goal.currency)}\n"
        f"Прогресс: {bar} {progress}%\n"
        f"{plan_status}"
    )
    for row in participants_rows:
        try:
            await message.bot.send_message(int(row["telegram_id"]), notify_text)
        except Exception:
            continue


@router.message(WithdrawalAdd.amount)
async def withdraw_amount(message: Message, state: FSMContext, db: Database) -> None:
    data = await state.get_data()
    goal_id = data.get("goal_id")
    if not goal_id:
        await state.clear()
        await message.answer("Не удалось определить цель. Попробуйте снова.")
        return
    amount = _parse_amount(message.text)
    if not amount:
        await message.answer("Введите корректную сумму больше 0.")
        return
    goal = db.get_goal(int(goal_id))
    if not goal:
        await state.clear()
        await message.answer("Цель не найдена.")
        return
    if amount > goal.current_amount:
        await message.answer("Списать больше накопленного нельзя.")
        return
    db.add_withdrawal(message.from_user.id, int(goal_id), amount, comment=None)
    updated = db.get_goal(int(goal_id))
    await state.clear()
    if not updated:
        await message.answer("Списание выполнено.")
        return
    await message.answer(
        "Списание выполнено.\n"
        f"Осталось в копилке: {format_amount(updated.current_amount, updated.currency)}"
    )


@router.message(PlanSet.amount)
async def set_plan_amount(message: Message, state: FSMContext, db: Database) -> None:
    data = await state.get_data()
    goal_id = data.get("goal_id")
    user_id = data.get("user_id")
    if not goal_id or not user_id:
        await state.clear()
        await message.answer("Не удалось определить участника. Попробуйте снова.")
        return
    amount = _parse_amount(message.text)
    if amount is None:
        await message.answer("Введите корректную сумму больше 0.")
        return
    db.set_participant_monthly(int(goal_id), int(user_id), int(amount))
    await state.clear()
    await message.answer("Сумма назначена.")


@router.message(PlanPeriod.start)
async def set_plan_start(message: Message, state: FSMContext) -> None:
    parsed = _parse_start_month(message.text)
    if not parsed:
        await message.answer("Введите месяц и год, например 03.2025 или 2025-03.")
        return
    year, month = parsed
    await state.update_data(start_year=year, start_month=month)
    await state.set_state(PlanPeriod.duration)
    await message.answer("Введите длительность (например 6м или 1г):")


@router.message(PlanPeriod.duration)
async def set_plan_duration(message: Message, state: FSMContext, db: Database) -> None:
    duration = _parse_duration(message.text)
    if not duration or duration <= 0:
        await message.answer("Введите длительность числом, например 6м или 1г.")
        return
    data = await state.get_data()
    goal_id = data.get("goal_id")
    if not goal_id:
        await state.clear()
        await message.answer("Не удалось определить цель. Попробуйте снова.")
        return
    db.set_goal_plan_period(int(goal_id), int(data["start_year"]), int(data["start_month"]), int(duration))
    await state.clear()
    await message.answer("Период плана сохранен.")


async def _send_share_link(
    message: Message,
    db: Database,
    goal: Goal,
    bot: Bot | None = None,
) -> None:
    if bot is None:
        bot = message.bot
    me = await bot.get_me()
    token = db.ensure_share_token(goal.id)
    link = f"https://t.me/{me.username}?start=join_{token}"
    await message.answer(
        "Ссылка для приглашения друзей:\n"
        f"{link}"
    )


async def _start_plan_period(message: Message, state: FSMContext, goal: Goal) -> None:
    await state.set_state(PlanPeriod.start)
    await state.update_data(goal_id=goal.id)
    await message.answer("Введите месяц и год начала (например 03.2025):")


async def _show_plan_menu(message: Message, db: Database, goal: Goal) -> None:
    participants_rows = list(db.list_goal_participants(goal.id))
    participants = []
    for row in participants_rows:
        label = username_or_id(row["username"], row["telegram_id"])
        amount = int(row["monthly_amount"] or 0)
        participants.append(
            {
                "user_id": int(row["user_id"]),
                "label": f"{label} ({amount})",
                "monthly_amount": amount,
            }
        )
    if not participants:
        await message.answer("У цели пока нет участников.")
        return
    await message.answer(
        "Выберите участника и задайте ежемесячную сумму:",
        reply_markup=participants_keyboard(goal.id, participants),
    )


async def _send_calendar(message: Message, db: Database, goal: Goal) -> None:
    participants_rows = list(db.list_goal_participants(goal.id))
    participants = []
    today = date.today()
    start_year = goal.plan_start_year or today.year
    start_month = goal.plan_start_month or today.month
    if _month_index(start_year, start_month) > _month_index(today.year, today.month):
        active_year, active_month = start_year, start_month
    else:
        active_year, active_month = today.year, today.month
    paid_this_month = db.get_contributions_for_month(goal.id, active_year, active_month)
    for row in participants_rows:
        participants.append(
            {
                "label": username_or_id(row["username"], row["telegram_id"]),
                "user_id": int(row["user_id"]),
                "monthly_amount": int(row["monthly_amount"] or 0),
            }
        )
    if not participants:
        await message.answer("У цели пока нет участников.")
        return
    await message.answer(
        _build_schedule(
            goal,
            participants,
            paid_this_month,
            start_year,
            start_month,
            goal.plan_duration_months,
        )
    )

