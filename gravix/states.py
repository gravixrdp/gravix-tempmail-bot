from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class InboxFlow(StatesGroup):
    waiting_local = State()
    choosing_domain = State()


class AdminFlow(StatesGroup):
    broadcast_text = State()
    broadcast_preview = State()
    find_user = State()
    ban_reason = State()
