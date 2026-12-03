from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class InboxFlow(StatesGroup):
    waiting_local = State()


class AdminFlow(StatesGroup):
    grant_amount = State()
    broadcast_text = State()
