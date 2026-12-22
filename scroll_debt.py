"""Скролл-долг для Windows.

Отслеживает открытые сайты/приложения (включая YouTube в любом браузере),
позволяет выбрать несколько приложений сразу, поддерживает автозагрузку Windows
и при истечении таймера открывает напоминание на весь экран.
"""

from __future__ import annotations

import json
import os
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Dict, Optional

from tracker import Tracker, load_catalog
from win_utils import get_active_window, is_autostart_enabled, set_autostart

POLL_MS = 1000

# Палитра (тёплая светлая тема для окна настроек, тёмный контрастный оверлей)
BG = "#F6F5F1"
CARD = "#FFFFFF"
TEXT = "#1D1D1F"
MUTED = "#6E6E73"
ACCENT = "#D93829"
ACCENT_HOVER = "#B92B1E"
GREEN = "#1F8A4C"
BORDER = "#E5E5E0"
OVERLAY_BG = "#111216"
OVERLAY_CARD = "#1C1E26"


def settings_path() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home()) / "ScrollDebt"
    base.mkdir(parents=True, exist_ok=True)
    return base / "settings.json"


def load_settings(catalog: dict) -> dict:
    default_act = catalog["activities"][0]
    defaults = {
        "selected_apps": ["youtube"],
        "custom_keywords": "",
        "minutes": 5,
        "activity_id": default_act["id"],
        "amount": default_act["default_amount"],
        "autostart": False,
        "debt": {},
    }
    p = settings_path()
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update(data)
        except (OSError, json.JSONDecodeError):
            pass
    return defaults


def save_settings(data: dict) -> None:
    try:
        settings_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def format_mmss(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    return f"{s // 60:02d}:{s % 60:02d}"


class FullscreenAlert(tk.Toplevel):
    """Полноэкранное окно долга, открывающееся поверх всех окон."""

    def __init__(
        self,
        parent: tk.Tk,
        activity: dict,
        count: int,
        app_name: str,
        on_done,
        on_snooze,
    ) -> None:
        super().__init__(parent)
        self.activity = activity
        self.count = count
        self.on_done = on_done
        self.on_snooze = on_snooze
        self.plank_left = count if activity.get("timed") else 0
        self.plank_running = False
        self._after_id: Optional[str] = None

        self.title("Скролл-долг")
        self.configure(bg=OVERLAY_BG)
        self.attributes("-fullscreen", True)
        self.attributes("-topmost", True)
        self.lift()
        self.focus_force()
        self.protocol("WM_DELETE_WINDOW", self._snooze)
        self.bind("<Escape>", lambda _e: self._snooze())

        wrapper = tk.Frame(self, bg=OVERLAY_BG)
        wrapper.place(relx=0.5, rely=0.5, anchor="center")

        tk.Label(
            wrapper,
            text=f"Время в {app_name} истекло",
            font=("Segoe UI", 16),
            fg="#FF6B5C",
            bg=OVERLAY_BG,
        ).pack(pady=(0, 12))

        tk.Label(
            wrapper,
            text=f"Пора сделать {activity['name'].lower()}",
            font=("Segoe UI", 36, "bold"),
            fg="#FFFFFF",
            bg=OVERLAY_BG,
        ).pack(pady=(0, 8))

        self.counter_label = tk.Label(
            wrapper,
            text=f"{count} {activity['unit']}",
            font=("Segoe UI", 72, "bold"),
            fg="#FFFFFF",
            bg=OVERLAY_BG,
        )
        self.counter_label.pack(pady=(8, 28))

        btn_row = tk.Frame(wrapper, bg=OVERLAY_BG)
        btn_row.pack()

        if activity.get("timed"):
            self.start_btn = tk.Button(
                btn_row,
                text="Начать отсчёт",
                font=("Segoe UI", 16, "bold"),
                bg=ACCENT,
                fg="#FFFFFF",
                activebackground=ACCENT_HOVER,
                activeforeground="#FFFFFF",
                relief="flat",
                padx=34,
                pady=16,
                cursor="hand2",
                command=self._toggle_plank,
            )
            self.start_btn.pack(side="left", padx=10)

        self.done_btn = tk.Button(
            btn_row,
            text="Я сделал",
            font=("Segoe UI", 16, "bold"),
            bg=GREEN,
            fg="#FFFFFF",
            activebackground="#176D3C",
            activeforeground="#FFFFFF",
            relief="flat",
            padx=34,
            pady=16,
            cursor="hand2",
            command=self._finish,
        )
        self.done_btn.pack(side="left", padx=10)

        tk.Button(
            wrapper,
            text="Свернуть (долг останется)",
            font=("Segoe UI", 12),
            bg=OVERLAY_BG,
            fg="#8E8E93",
            activebackground=OVERLAY_BG,
            activeforeground="#FFFFFF",
            relief="flat",
            cursor="hand2",
            command=self._snooze,
        ).pack(pady=(26, 0))

    def _toggle_plank(self) -> None:
        if self.plank_running:
            self.plank_running = False
            if self._after_id:
                self.after_cancel(self._after_id)
                self._after_id = None
            self.start_btn.config(text="Продолжить")
        else:
            self.plank_running = True
            self.start_btn.config(text="Пауза")
            self._tick_plank()

    def _tick_plank(self) -> None:
        if not self.plank_running:
            return
        if self.plank_left <= 0:
            self._finish()
            return
        self.plank_left -= 1
        self.counter_label.config(text=f"{self.plank_left} {self.activity['unit']}")
        self._after_id = self.after(1000, self._tick_plank)

    def _finish(self) -> None:
        if self._after_id:
            self.after_cancel(self._after_id)
        self.destroy()
        self.on_done(self.activity["id"], self.count)

    def _snooze(self) -> None:
        if self._after_id:
            self.after_cancel(self._after_id)
        self.destroy()
        self.on_snooze()


class ScrollDebtApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.catalog = load_catalog()
        self.cfg = load_settings(self.catalog)
        self.activities_by_id: Dict[str, dict] = {a["id"]: a for a in self.catalog["activities"]}

        self.tracker = Tracker(
            minutes=int(self.cfg["minutes"]),
            activity_id=self.cfg["activity_id"],
            amount=int(self.cfg["amount"]),
            selected_apps=list(self.cfg["selected_apps"]),
            custom_keywords=[k.strip() for k in str(self.cfg["custom_keywords"]).split(",") if k.strip()],
            debt=dict(self.cfg.get("debt") or {}),
        )
        self.alert_win: Optional[FullscreenAlert] = None
        self.last_match: Optional[str] = None
        self.app_vars: Dict[str, tk.BooleanVar] = {}

        self._build_ui()
        self._tick()

    def _build_ui(self) -> None:
        self.root.title("Скролл-долг")
        self.root.configure(bg=BG)
        self.root.geometry("500x680")
        self.root.minsize(460, 620)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        main = tk.Frame(self.root, bg=BG, padx=22, pady=18)
        main.pack(fill="both", expand=True)

        # Заголовок
        tk.Label(main, text="Скролл-долг", font=("Segoe UI", 22, "bold"), fg=TEXT, bg=BG).pack(anchor="w")
        tk.Label(
            main,
            text="Следит за выбранными сайтами и приложениями и открывает упражнение на весь экран",
            font=("Segoe UI", 10),
            fg=MUTED,
            bg=BG,
            wraplength=440,
            justify="left",
        ).pack(anchor="w", pady=(2, 14))

        # Карточка статуса
        status_card = tk.Frame(main, bg=CARD, highlightbackground=BORDER, highlightthickness=1, padx=16, pady=14)
        status_card.pack(fill="x", pady=(0, 14))

        top_row = tk.Frame(status_card, bg=CARD)
        top_row.pack(fill="x")
        self.status_label = tk.Label(top_row, text="Ожидание", font=("Segoe UI", 12, "bold"), fg=TEXT, bg=CARD)
        self.status_label.pack(side="left")
        self.timer_label = tk.Label(top_row, text="05:00", font=("Segoe UI", 18, "bold"), fg=ACCENT, bg=CARD)
        self.timer_label.pack(side="right")

        self.debt_label = tk.Label(status_card, text="Долга нет", font=("Segoe UI", 10), fg=MUTED, bg=CARD)
        self.debt_label.pack(anchor="w", pady=(6, 0))

        # Выбор приложений / сайтов (несколько сразу)
        apps_card = tk.Frame(main, bg=CARD, highlightbackground=BORDER, highlightthickness=1, padx=16, pady=14)
        apps_card.pack(fill="x", pady=(0, 14))

        tk.Label(
            apps_card,
            text="За чем следить (можно выбрать несколько)",
            font=("Segoe UI", 11, "bold"),
            fg=TEXT,
            bg=CARD,
        ).pack(anchor="w", pady=(0, 8))

        grid = tk.Frame(apps_card, bg=CARD)
        grid.pack(fill="x")
        for idx, app in enumerate(self.catalog["apps"]):
            var = tk.BooleanVar(value=app["id"] in self.tracker.selected_apps)
            self.app_vars[app["id"]] = var
            cb = tk.Checkbutton(
                grid,
                text=app["name"],
                variable=var,
                font=("Segoe UI", 10),
                bg=CARD,
                fg=TEXT,
                activebackground=CARD,
                selectcolor=CARD,
                command=self._save_from_ui,
            )
            cb.grid(row=idx // 2, column=idx % 2, sticky="w", padx=(0, 20), pady=2)

        tk.Label(
            apps_card,
            text="Свои слова в заголовке окна (через запятую):",
            font=("Segoe UI", 9),
            fg=MUTED,
            bg=CARD,
        ).pack(anchor="w", pady=(10, 2))
        self.custom_var = tk.StringVar(value=str(self.cfg.get("custom_keywords", "")))
        custom_entry = tk.Entry(apps_card, textvariable=self.custom_var, font=("Segoe UI", 10), relief="solid", bd=1)
        custom_entry.pack(fill="x")
        custom_entry.bind("<FocusOut>", lambda _e: self._save_from_ui())
        custom_entry.bind("<Return>", lambda _e: self._save_from_ui())

        # Правило (время + упражнение + количество)
        rule_card = tk.Frame(main, bg=CARD, highlightbackground=BORDER, highlightthickness=1, padx=16, pady=14)
        rule_card.pack(fill="x", pady=(0, 14))

        tk.Label(rule_card, text="Правило", font=("Segoe UI", 11, "bold"), fg=TEXT, bg=CARD).pack(anchor="w", pady=(0, 8))

        row1 = tk.Frame(rule_card, bg=CARD)
        row1.pack(fill="x", pady=4)
        tk.Label(row1, text="Интервал (минут подряд):", font=("Segoe UI", 10), fg=TEXT, bg=CARD).pack(side="left")
        self.minutes_var = tk.IntVar(value=self.tracker.minutes)
        min_spin = tk.Spinbox(row1, from_=1, to=60, width=6, textvariable=self.minutes_var, font=("Segoe UI", 10), command=self._save_from_ui)
        min_spin.pack(side="right")
        min_spin.bind("<FocusOut>", lambda _e: self._save_from_ui())

        row2 = tk.Frame(rule_card, bg=CARD)
        row2.pack(fill="x", pady=4)
        tk.Label(row2, text="Упражнение:", font=("Segoe UI", 10), fg=TEXT, bg=CARD).pack(side="left")
        act_names = [a["name"] for a in self.catalog["activities"]]
        current_act = self.activities_by_id.get(self.tracker.activity_id, self.catalog["activities"][0])
        self.activity_var = tk.StringVar(value=current_act["name"])
        act_combo = ttk.Combobox(row2, textvariable=self.activity_var, values=act_names, state="readonly", width=16)
        act_combo.pack(side="right")
        act_combo.bind("<<ComboboxSelected>>", self._on_activity_change)

        row3 = tk.Frame(rule_card, bg=CARD)
        row3.pack(fill="x", pady=4)
        self.amount_label = tk.Label(
            row3,
            text=f"Количество ({current_act['unit']}):",
            font=("Segoe UI", 10),
            fg=TEXT,
            bg=CARD,
        )
        self.amount_label.pack(side="left")
        self.amount_var = tk.IntVar(value=self.tracker.amount)
        amt_spin = tk.Spinbox(row3, from_=1, to=200, width=6, textvariable=self.amount_var, font=("Segoe UI", 10), command=self._save_from_ui)
        amt_spin.pack(side="right")
        amt_spin.bind("<FocusOut>", lambda _e: self._save_from_ui())

        # Автозагрузка
        opts_card = tk.Frame(main, bg=CARD, highlightbackground=BORDER, highlightthickness=1, padx=16, pady=12)
        opts_card.pack(fill="x", pady=(0, 14))
        self.autostart_var = tk.BooleanVar(
            value=is_autostart_enabled() if sys.platform == "win32" else bool(self.cfg.get("autostart", False))
        )
        tk.Checkbutton(
            opts_card,
            text="Запускать автоматически при включении ПК",
            variable=self.autostart_var,
            font=("Segoe UI", 10),
            bg=CARD,
            fg=TEXT,
            activebackground=CARD,
            selectcolor=CARD,
            command=self._toggle_autostart,
        ).pack(anchor="w")

        # Кнопки
        btn_row = tk.Frame(main, bg=BG)
        btn_row.pack(fill="x")
        tk.Button(
            btn_row,
            text="Проверить экран",
            font=("Segoe UI", 10, "bold"),
            bg=ACCENT,
            fg="#FFFFFF",
            activebackground=ACCENT_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            padx=18,
            pady=10,
            cursor="hand2",
            command=self._test_alert,
        ).pack(side="left")
        tk.Button(
            btn_row,
            text="Сбросить таймер",
            font=("Segoe UI", 10),
            bg="#E9E9E4",
            fg=TEXT,
            relief="flat",
            padx=16,
            pady=10,
            cursor="hand2",
            command=self._reset_timer,
        ).pack(side="right")

    def _on_activity_change(self, _event=None) -> None:
        name = self.activity_var.get()
        for act in self.catalog["activities"]:
            if act["name"] == name:
                self.amount_var.set(act["default_amount"])
                self.amount_label.config(text=f"Количество ({act['unit']}):")
                break
        self._save_from_ui()

    def _toggle_autostart(self) -> None:
        enabled = bool(self.autostart_var.get())
        if sys.platform == "win32":
            set_autostart(enabled)
        self._save_from_ui()

    def _save_from_ui(self) -> None:
        selected = [app_id for app_id, var in self.app_vars.items() if var.get()]
        custom_raw = self.custom_var.get()
        try:
            minutes = max(1, min(60, int(self.minutes_var.get())))
        except (ValueError, tk.TclError):
            minutes = self.tracker.minutes
        try:
            amount = max(1, min(200, int(self.amount_var.get())))
        except (ValueError, tk.TclError):
            amount = self.tracker.amount

        act_name = self.activity_var.get()
        act_id = self.tracker.activity_id
        for act in self.catalog["activities"]:
            if act["name"] == act_name:
                act_id = act["id"]
                break

        self.tracker.selected_apps = selected
        self.tracker.custom_keywords = [k.strip() for k in custom_raw.split(",") if k.strip()]
        self.tracker.minutes = minutes
        self.tracker.activity_id = act_id
        self.tracker.amount = amount

        self.cfg = {
            "selected_apps": selected,
            "custom_keywords": custom_raw,
            "minutes": minutes,
            "activity_id": act_id,
            "amount": amount,
            "autostart": bool(self.autostart_var.get()),
            "debt": self.tracker.total_debt_items(),
        }
        save_settings(self.cfg)

    def _reset_timer(self) -> None:
        self.tracker.reset_streak()

    def _test_alert(self) -> None:
        act = self.activities_by_id.get(self.tracker.activity_id, self.catalog["activities"][0])
        self._show_fullscreen(act, self.tracker.amount, self.last_match or "YouTube")

    def _show_fullscreen(self, activity: dict, count: int, app_name: str) -> None:
        if self.alert_win is not None and self.alert_win.winfo_exists():
            self.alert_win.lift()
            self.alert_win.focus_force()
            return
        self.alert_win = FullscreenAlert(
            self.root,
            activity=activity,
            count=count,
            app_name=app_name,
            on_done=self._on_debt_paid,
            on_snooze=self._on_alert_snoozed,
        )

    def _on_debt_paid(self, activity_id: str, count: int) -> None:
        self.tracker.pay(activity_id, count)
        self.tracker.reset_streak()
        self.alert_win = None
        self._save_from_ui()

    def _on_alert_snoozed(self) -> None:
        self.alert_win = None

    def _tick(self) -> None:
        now = time.monotonic()
        title, proc = get_active_window()
        match = self.tracker.matches_window(title, proc, self.catalog)
        if match:
            self.last_match = match

        triggered = self.tracker.update(match, now)
        if triggered is not None:
            act = self.activities_by_id.get(self.tracker.activity_id, self.catalog["activities"][0])
            self._save_from_ui()
            self._show_fullscreen(act, triggered, match or self.last_match or "приложении")

        # Обновление интерфейса
        if match:
            self.status_label.config(text=f"Отсчёт: {match}", fg=ACCENT)
        elif self.tracker.current_elapsed(now) > 0:
            self.status_label.config(text="Пауза (серия не сброшена)", fg=MUTED)
        else:
            self.status_label.config(text="Ожидание", fg=TEXT)

        self.timer_label.config(text=format_mmss(self.tracker.remaining_seconds(now)))

        debt = self.tracker.total_debt_items()
        if debt:
            parts = []
            for aid, cnt in debt.items():
                act = self.activities_by_id.get(aid)
                if act:
                    parts.append(f"{act['name'].lower()}: {cnt} {act['unit']}")
            self.debt_label.config(text="Долг: " + ", ".join(parts), fg=ACCENT)
        else:
            self.debt_label.config(text="Долга нет", fg=MUTED)

        self.root.after(POLL_MS, self._tick)

    def _on_close(self) -> None:
        self._save_from_ui()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    ScrollDebtApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
