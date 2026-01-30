from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import Goal


def goal_actions_keyboard(goal_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Внести", callback_data=f"goal_action:{goal_id}:add")
    builder.button(text="➖ Снять", callback_data=f"goal_action:{goal_id}:withdraw")
    builder.button(text="📊 Статистика", callback_data=f"goal_action:{goal_id}:stats")
    builder.button(text="🔄 Обновить статистику", callback_data=f"goal_action:{goal_id}:reset_stats")
    builder.button(text="↩️ Восстановить статистику", callback_data=f"goal_action:{goal_id}:restore_stats")
    builder.button(text="🔗 Поделиться", callback_data=f"goal_action:{goal_id}:share")
    builder.button(text="🧾 План", callback_data=f"goal_action:{goal_id}:plan")
    builder.button(text="🗓 Календарь", callback_data=f"goal_action:{goal_id}:calendar")
    builder.button(text="🧭 Период", callback_data=f"goal_action:{goal_id}:period")
    builder.adjust(2, 2, 2, 2)
    return builder.as_markup()


def goal_picker_keyboard(goals: list[Goal], action: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for goal in goals:
        builder.button(text=goal.title, callback_data=f"goal_action:{goal.id}:{action}")
    builder.adjust(1)
    return builder.as_markup()


def participants_keyboard(
    goal_id: int,
    participants: list[dict[str, object]],
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for participant in participants:
        name = str(participant["label"])
        builder.button(text=name, callback_data=f"goal_plan:{goal_id}:{participant['user_id']}")
    builder.adjust(1)
    return builder.as_markup()


def reset_confirm_keyboard(goal_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Да, сбросить", callback_data=f"goal_action:{goal_id}:reset_confirm")
    builder.button(text="↩️ Отмена", callback_data=f"goal_action:{goal_id}:reset_cancel")
    builder.adjust(2)
    return builder.as_markup()

