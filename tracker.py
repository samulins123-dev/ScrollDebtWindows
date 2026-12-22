"""Логика отслеживания времени подряд и расчёта долга (не зависит от ОС и UI)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

PAUSE_SECONDS = 30.0  # Выход короче 30 с не обрывает серию
MAX_SETS = 12  # Предел подходов за одну серию


def load_catalog(path: Optional[Path] = None) -> dict:
    p = path or Path(__file__).with_name("catalog.json")
    return json.loads(p.read_text(encoding="utf-8"))


@dataclass
class Tracker:
    minutes: int = 5
    activity_id: str = "pushup"
    amount: int = 5
    selected_apps: List[str] = field(default_factory=lambda: ["youtube"])
    custom_keywords: List[str] = field(default_factory=list)

    opened_at: Optional[float] = None
    closed_at: Optional[float] = None
    spent: float = 0.0
    sets: int = 0
    debt: Dict[str, int] = field(default_factory=dict)

    @property
    def interval_seconds(self) -> float:
        return max(1, int(self.minutes)) * 60.0

    def is_running(self) -> bool:
        return self.opened_at is not None

    def matches_window(self, title: str, process_name: str, catalog: dict) -> Optional[str]:
        """Возвращает человекочитаемое имя совпавшего сайта/приложения или None."""
        t = (title or "").lower()
        p = (process_name or "").lower()

        for app in catalog["apps"]:
            if app["id"] not in self.selected_apps:
                continue
            if p and any(proc in p for proc in app.get("processes", [])):
                return app["name"]
            if t and any(kw in t for kw in app.get("titles", [])):
                return app["name"]

        for kw in self.custom_keywords:
            clean = kw.strip().lower()
            if clean and (clean in t or (p and clean in p)):
                return kw.strip()
        return None

    def update(self, active_match: Optional[str], now: float) -> Optional[int]:
        """Обновляет состояние на текущем тике.

        Возвращает новое значение долга, если именно сейчас подошёл срок подхода.
        """
        if active_match:
            if self.opened_at is None:
                goes_on = self.closed_at is not None and (now - self.closed_at) <= PAUSE_SECONDS
                if not goes_on:
                    self.spent = 0.0
                    self.sets = 0
                self.opened_at = now
                self.closed_at = None
        else:
            if self.opened_at is not None:
                self.spent += max(0.0, now - self.opened_at)
                self.opened_at = None
                self.closed_at = now

        triggered: Optional[int] = None
        if self.opened_at is not None and self.sets < MAX_SETS:
            elapsed = self.spent + (now - self.opened_at)
            needed = (self.sets + 1) * self.interval_seconds
            while elapsed >= needed and self.sets < MAX_SETS:
                self.sets += 1
                self.debt[self.activity_id] = self.debt.get(self.activity_id, 0) + self.amount
                triggered = self.debt[self.activity_id]
                needed = (self.sets + 1) * self.interval_seconds
        return triggered

    def current_elapsed(self, now: float) -> float:
        if self.opened_at is not None:
            return self.spent + max(0.0, now - self.opened_at)
        if self.closed_at is not None and (now - self.closed_at) <= PAUSE_SECONDS:
            return self.spent
        return 0.0

    def remaining_seconds(self, now: float) -> float:
        if self.sets >= MAX_SETS:
            return 0.0
        elapsed = self.current_elapsed(now)
        target = (self.sets + 1) * self.interval_seconds
        return max(0.0, target - elapsed)

    def reset_streak(self) -> None:
        self.opened_at = None
        self.closed_at = None
        self.spent = 0.0
        self.sets = 0

    def pay(self, activity_id: str, count: int) -> int:
        left = self.debt.get(activity_id, 0) - max(0, int(count))
        if left > 0:
            self.debt[activity_id] = left
            return left
        self.debt.pop(activity_id, None)
        return 0

    def total_debt_items(self) -> Dict[str, int]:
        return {k: v for k, v in self.debt.items() if v > 0}
