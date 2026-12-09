# -*- coding: utf-8 -*-
"""Телефон компаниясы абоненттерін есепке алу жүйесінің графикалық интерфейсі.
Tkinter + sqlite3. Алдымен telecom.py және queries.py іске қосылуы тиіс."""

import csv
import re
import sqlite3
import time
import tkinter as tk
import tkinter.font as tkfont
from datetime import date
from tkinter import filedialog, messagebox, ttk

DB_NAME = "telecom.db"
METHODS = ("Kaspi", "Карта", "Қолма-қол")
BG = "#f4f6f9"                     # терезенің фон түсі
PHONE_RE = re.compile(r"^\+7 \d{3} \d{3} \d{4}$")

# Дайын есептер: (атауы, SQL-сұратым) - 3.6-3.9 бөлімдеріндегі сұратымдар
REPORTS = [
    ("Баланс орташа мәннен жоғары абоненттер",
     "SELECT full_name, balance FROM subscribers WHERE balance > "
     "(SELECT AVG(balance) FROM subscribers) ORDER BY balance DESC"),
    ("Тарифтер бойынша абоненттер саны",
     "SELECT t.name AS tariff, COUNT(s.id) AS subscribers_cnt, "
     "t.monthly_fee FROM tariffs t LEFT JOIN subscribers s "
     "ON s.tariff_id = t.id GROUP BY t.id ORDER BY subscribers_cnt DESC"),
    ("Төлем тәсілдері бойынша сома",
     "SELECT method, COUNT(*) AS payments_cnt, SUM(amount) AS total_sum "
     "FROM payments GROUP BY method ORDER BY total_sum DESC"),
    ("Айлар бойынша түскен төлемдер",
     "SELECT substr(pay_date, 1, 7) AS month, COUNT(*) AS payments_cnt, "
     "SUM(amount) AS total_sum FROM payments GROUP BY month ORDER BY month"),
    ("Тарифтер бойынша түскен төлем (3 кесте)",
     "SELECT t.name AS tariff, COUNT(p.id) AS payments_cnt, "
     "SUM(p.amount) AS total_sum FROM payments p "
     "JOIN subscribers s ON s.id = p.subscriber_id "
     "JOIN tariffs t ON t.id = s.tariff_id GROUP BY t.name "
     "ORDER BY total_sum DESC"),
    ("Айлық төлемге баланс жетпейтін абоненттер",
     "SELECT s.full_name, s.balance, t.monthly_fee, "
     "t.monthly_fee - s.balance AS shortfall FROM subscribers s "
     "JOIN tariffs t ON t.id = s.tariff_id WHERE s.balance < t.monthly_fee "
     "ORDER BY shortfall DESC"),
    ("Абоненттердің қоңырау статистикасы",
     "SELECT s.full_name, COUNT(c.id) AS calls_cnt, "
     "SUM(c.duration_sec) / 60 AS minutes, SUM(c.cost) AS total_cost "
     "FROM subscribers s JOIN calls c ON c.subscriber_id = s.id "
     "GROUP BY s.id ORDER BY minutes DESC"),
    ("Шетелге қоңырау шалған абоненттер",
     "SELECT id, full_name, phone_number FROM subscribers WHERE id IN "
     "(SELECT subscriber_id FROM calls WHERE destination NOT LIKE '+7%')"),
    ("Төлемі жоқ абоненттер",
     "SELECT s.full_name, s.phone_number, s.balance FROM subscribers s "
     "LEFT JOIN payments p ON p.subscriber_id = s.id "
     "WHERE p.id IS NULL"),
]


class SubscriberDialog(tk.Toplevel):
    """Абонентті қосу немесе өзгерту терезесі."""

    def __init__(self, app, subscriber=None):
        super().__init__(app)
        self.app, self.subscriber, self.saved = app, subscriber, False
        self.title("Абонент деректерін өзгерту" if subscriber
                   else "Жаңа абонент қосу")
        self.resizable(False, False)
        self.configure(padx=18, pady=14, bg=BG)
        self.vars = {key: tk.StringVar() for key in
                     ("name", "phone", "tariff", "date", "address", "balance")}
        labels = (("name", "Аты-жөні"), ("phone", "Телефон нөмірі"),
                  ("tariff", "Тариф"), ("date", "Тіркелген күні"),
                  ("address", "Мекенжайы"), ("balance", "Баланс, тг"))
        for row, (key, text) in enumerate(labels):
            ttk.Label(self, text=text + ":").grid(
                row=row, column=0, sticky="w", pady=5, padx=(0, 12))
            if key == "tariff":
                widget = ttk.Combobox(self, textvariable=self.vars[key],
                                      values=app.tariff_names, width=34,
                                      state="readonly")
            else:
                widget = ttk.Entry(self, textvariable=self.vars[key], width=37)
            widget.grid(row=row, column=1, pady=5)
        self.vars["tariff"].set(app.tariff_names[0])
        self.vars["date"].set(app.today())
        self.vars["balance"].set("0")
        if subscriber:                       # өзгерту режимі: мәндерді толтыру
            sid, name, phone, tariff, reg, address, balance = subscriber
            for key, value in zip(self.vars, (name, phone, tariff, reg,
                                              address, balance)):
                self.vars[key].set(value)
        buttons = ttk.Frame(self)
        buttons.grid(row=6, column=0, columnspan=2, pady=(14, 0), sticky="e")
        ttk.Button(buttons, text="Сақтау", style="Accent.TButton",
                   command=self.save).pack(side="left", padx=6)
        ttk.Button(buttons, text="Болдырмау",
                   command=self.destroy).pack(side="left")
        self.transient(app)
        self.grab_set()

    def save(self):
        v = {key: var.get().strip() for key, var in self.vars.items()}
        if not all(v.values()):
            return messagebox.showerror("Қате", "Барлық өрістерді толтырыңыз.",
                                        parent=self)
        if not PHONE_RE.match(v["phone"]):
            return messagebox.showerror(
                "Қате", "Телефон нөмірі +7 XXX XXX XXXX пішімінде болуы тиіс.",
                parent=self)
        if not v["balance"].lstrip("-").isdigit():
            return messagebox.showerror("Қате", "Баланс бүтін сан болуы тиіс.",
                                        parent=self)
        tariff_id = self.app.tariff_ids[v["tariff"]]
        try:
            if self.subscriber:
                self.app.db.execute(
                    "UPDATE subscribers SET full_name = ?, phone_number = ?, "
                    "tariff_id = ?, reg_date = ?, address = ?, balance = ? "
                    "WHERE id = ?", (v["name"], v["phone"], tariff_id,
                                     v["date"], v["address"],
                                     int(v["balance"]), self.subscriber[0]))
            else:
                self.app.db.execute(
                    "INSERT INTO subscribers (full_name, phone_number, "
                    "tariff_id, reg_date, address, balance) "
                    "VALUES (?, ?, ?, ?, ?, ?)", (v["name"], v["phone"],
                                                  tariff_id, v["date"],
                                                  v["address"],
                                                  int(v["balance"])))
            self.app.db.commit()
        except sqlite3.IntegrityError:
            self.app.db.rollback()
            return messagebox.showerror(
                "Қате", "Бұл телефон нөмірі бұрыннан тіркелген.", parent=self)
        self.saved = True
        self.destroy()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Телефон компаниясы - абоненттерді есепке алу")
        self.geometry("1020x640")
        self.db = sqlite3.connect(DB_NAME)
        self.db.execute("PRAGMA foreign_keys = ON")   # сыртқы кілттер қосулы
        self.setup_style()
        self.load_tariffs()
        header = tk.Frame(self, bg="#1f3a5f")
        header.pack(fill="x")
        tk.Label(header, text="Абоненттерді есепке алу жүйесі", fg="white",
                 bg="#1f3a5f", font=(self.font, 15, "bold")).pack(
                     side="left", padx=18, pady=12)
        tk.Label(header, text="telecom.db  |  SQLite", fg="#b8c7dc",
                 bg="#1f3a5f").pack(side="right", padx=18)
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True, padx=10, pady=(10, 0))
        self.status = tk.StringVar()
        tk.Label(self, textvariable=self.status, anchor="w", bg="#e8edf3",
                 padx=12, pady=4).pack(fill="x", side="bottom")
        self.build_subscribers_tab()
        self.build_payments_tab()
        self.build_calls_tab()
        self.build_reports_tab()
        self.refresh_all()

    # ---------- қосалқы функциялар ----------
    def setup_style(self):
        families = set(tkfont.families())
        self.font = next((f for f in ("Segoe UI", "DejaVu Sans", "Arial")
                          if f in families), "TkDefaultFont")
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
            tkfont.nametofont(name).configure(family=self.font, size=10)
        tkfont.nametofont("TkFixedFont").configure(size=9)
        style = ttk.Style(self)
        style.theme_use("clam")
        self.configure(bg=BG)
        style.configure(".", background=BG)
        style.configure("Treeview", rowheight=26, borderwidth=0,
                        background="white", fieldbackground="white")
        style.configure("Treeview.Heading", font=(self.font, 10, "bold"),
                        background="#dfe6ee", padding=5)
        style.configure("TNotebook.Tab", padding=(18, 7),
                        background="#dfe6ee")
        style.map("TNotebook.Tab", background=[("selected", BG)])
        style.map("TCombobox", fieldbackground=[("readonly", "white")])
        style.configure("Accent.TButton", background="#2f6fdb",
                        foreground="white")
        style.map("Accent.TButton", background=[("active", "#2559b3")])

    def today(self):
        return date.today().isoformat()

    def load_tariffs(self):
        rows = self.db.execute("SELECT id, name FROM tariffs").fetchall()
        self.tariff_ids = {name: tid for tid, name in rows}
        self.tariff_names = [name for _, name in rows]

    def subscriber_choices(self):
        rows = self.db.execute(
            "SELECT id, full_name FROM subscribers ORDER BY full_name")
        return [f"{sid} · {name}" for sid, name in rows]

    @staticmethod
    def make_tree(parent, columns, widths, height=12):
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=columns, show="headings",
                            height=height)
        for col, width in zip(columns, widths):
            tree.heading(col, text=col)
            tree.column(col, width=width, anchor="w")
        bar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        return frame, tree

    @staticmethod
    def fill(tree, rows):
        tree.delete(*tree.get_children())
        for row in rows:
            tree.insert("", "end", values=row)

    def refresh_all(self):
        self.load_subscribers()
        self.load_payments()
        self.load_calls()
        count = self.db.execute(
            "SELECT COUNT(*) FROM subscribers").fetchone()[0]
        self.status.set(f"База: {DB_NAME}   |   Абоненттер саны: {count}")

    # ---------- 1-қойынды: абоненттер ----------
    def build_subscribers_tab(self):
        tab = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(tab, text="Абоненттер")
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 10))
        self.search = tk.StringVar()
        self.tariff_filter = tk.StringVar(value="Барлығы")
        self.only_low = tk.BooleanVar()
        ttk.Label(bar, text="Іздеу (аты-жөні / нөмір):").pack(side="left")
        entry = ttk.Entry(bar, textvariable=self.search, width=26)
        entry.pack(side="left", padx=(6, 16))
        entry.bind("<KeyRelease>", lambda e: self.load_subscribers())
        ttk.Label(bar, text="Тариф:").pack(side="left")
        combo = ttk.Combobox(bar, textvariable=self.tariff_filter, width=12,
                             state="readonly",
                             values=["Барлығы"] + self.tariff_names)
        combo.pack(side="left", padx=(6, 16))
        combo.bind("<<ComboboxSelected>>", lambda e: self.load_subscribers())
        ttk.Checkbutton(bar, text="Баланс < 1000 тг", variable=self.only_low,
                        command=self.load_subscribers).pack(side="left")
        cols = ("№", "Аты-жөні", "Телефон", "Тариф", "Тіркелген күні",
                "Мекенжайы", "Баланс, тг")
        frame, self.sub_tree = self.make_tree(
            tab, cols, (40, 250, 125, 85, 125, 210, 85), height=13)
        frame.pack(fill="both", expand=True)
        self.sub_tree.tag_configure("low", foreground="#c62828")
        buttons = ttk.Frame(tab)
        buttons.pack(fill="x", pady=(10, 0))
        ttk.Button(buttons, text="Қосу", style="Accent.TButton",
                   command=self.add_subscriber).pack(side="left")
        ttk.Button(buttons, text="Өзгерту",
                   command=self.edit_subscriber).pack(side="left", padx=8)
        ttk.Button(buttons, text="Жою",
                   command=self.delete_subscriber).pack(side="left")
        self.sub_count = tk.StringVar()
        ttk.Label(buttons, textvariable=self.sub_count).pack(side="right")

    def load_subscribers(self):
        sql = ("SELECT s.id, s.full_name, s.phone_number, t.name, s.reg_date, "
               "s.address, s.balance FROM subscribers s "
               "JOIN tariffs t ON t.id = s.tariff_id "
               "WHERE (s.full_name LIKE ? OR s.phone_number LIKE ?)")
        pattern = f"%{self.search.get().strip()}%"
        params = [pattern, pattern]
        if self.tariff_filter.get() != "Барлығы":
            sql += " AND t.name = ?"
            params.append(self.tariff_filter.get())
        if self.only_low.get():
            sql += " AND s.balance < 1000"
        rows = self.db.execute(sql + " ORDER BY s.id", params).fetchall()
        self.sub_tree.delete(*self.sub_tree.get_children())
        for row in rows:
            tag = ("low",) if row[6] < 1000 else ()
            self.sub_tree.insert("", "end", values=row, tags=tag)
        self.sub_count.set(f"Табылған абоненттер: {len(rows)}")

    def selected_subscriber(self):
        selection = self.sub_tree.selection()
        if not selection:
            messagebox.showinfo("Ескерту", "Алдымен абонентті таңдаңыз.")
            return None
        return self.sub_tree.item(selection[0])["values"]

    def add_subscriber(self):
        dialog = SubscriberDialog(self)
        self.wait_window(dialog)
        if dialog.saved:
            self.refresh_all()

    def edit_subscriber(self):
        subscriber = self.selected_subscriber()
        if subscriber:
            dialog = SubscriberDialog(self, subscriber)
            self.wait_window(dialog)
            if dialog.saved:
                self.refresh_all()

    def delete_subscriber(self):
        subscriber = self.selected_subscriber()
        if not subscriber or not messagebox.askyesno(
                "Жою", f"«{subscriber[1]}» абонентін жою керек пе?"):
            return
        try:
            self.db.execute("DELETE FROM subscribers WHERE id = ?",
                            (subscriber[0],))
            self.db.commit()
        except sqlite3.IntegrityError:     # ON DELETE RESTRICT іске қосылды
            self.db.rollback()
            messagebox.showerror(
                "Жою мүмкін емес", "Абонентте төлемдер немесе қоңыраулар бар, "
                "сондықтан оны жоюға болмайды.")
        self.refresh_all()

    # ---------- 2-қойынды: төлемдер ----------
    def build_payments_tab(self):
        tab = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(tab, text="Төлемдер")
        form = ttk.LabelFrame(tab, text=" Шотты толықтыру ", padding=12)
        form.pack(fill="x", pady=(0, 10))
        self.pay_sub = tk.StringVar()
        self.pay_sum = tk.StringVar()
        self.pay_method = tk.StringVar(value=METHODS[0])
        ttk.Label(form, text="Абонент:").grid(row=0, column=0, sticky="w")
        self.pay_combo = ttk.Combobox(form, textvariable=self.pay_sub,
                                      width=36, state="readonly")
        self.pay_combo.grid(row=0, column=1, padx=(6, 18))
        ttk.Label(form, text="Сома, тг:").grid(row=0, column=2)
        ttk.Entry(form, textvariable=self.pay_sum, width=10).grid(
            row=0, column=3, padx=(6, 18))
        ttk.Label(form, text="Тәсілі:").grid(row=0, column=4)
        ttk.Combobox(form, textvariable=self.pay_method, values=METHODS,
                     width=11, state="readonly").grid(row=0, column=5,
                                                      padx=(6, 18))
        ttk.Button(form, text="Толықтыру", style="Accent.TButton",
                   command=self.top_up).grid(row=0, column=6)
        frame, self.pay_tree = self.make_tree(
            tab, ("№", "Күні", "Абонент", "Сома, тг", "Тәсілі"),
            (50, 110, 330, 100, 120), height=13)
        frame.pack(fill="both", expand=True)
        self.pay_total = tk.StringVar()
        ttk.Label(tab, textvariable=self.pay_total).pack(anchor="e", pady=6)

    def load_payments(self):
        self.pay_combo["values"] = self.subscriber_choices()
        rows = self.db.execute(
            "SELECT p.id, p.pay_date, s.full_name, p.amount, p.method "
            "FROM payments p JOIN subscribers s ON s.id = p.subscriber_id "
            "ORDER BY p.pay_date DESC, p.id DESC").fetchall()
        self.fill(self.pay_tree, rows)
        total = sum(row[3] for row in rows)
        self.pay_total.set(f"Барлығы: {len(rows)} төлем, сома: {total} тг")

    def top_up(self):
        """Шотты толықтыру: баланс пен төлем жазбасы бір транзакцияда."""
        if not self.pay_sub.get() or not self.pay_sum.get().isdigit() \
                or int(self.pay_sum.get()) <= 0:
            return messagebox.showerror(
                "Қате", "Абонентті таңдап, соманы оң бүтін сан енгізіңіз.")
        sid = int(self.pay_sub.get().split(" · ")[0])
        amount = int(self.pay_sum.get())
        try:
            self.db.execute("UPDATE subscribers SET balance = balance + ? "
                            "WHERE id = ?", (amount, sid))
            self.db.execute(
                "INSERT INTO payments (subscriber_id, pay_date, amount, "
                "method) VALUES (?, ?, ?, ?)",
                (sid, self.today(), amount, self.pay_method.get()))
            self.db.commit()
        except sqlite3.Error as error:
            self.db.rollback()
            return messagebox.showerror("Қате", f"Төлем орындалмады: {error}")
        self.pay_sum.set("")
        self.refresh_all()

    # ---------- 3-қойынды: қоңыраулар ----------
    def build_calls_tab(self):
        tab = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(tab, text="Қоңыраулар")
        form = ttk.LabelFrame(tab, text=" Қоңырауды тіркеу ", padding=12)
        form.pack(fill="x", pady=(0, 10))
        self.call_sub = tk.StringVar()
        self.call_dest = tk.StringVar()
        self.call_sec = tk.StringVar()
        ttk.Label(form, text="Абонент:").grid(row=0, column=0, sticky="w")
        self.call_combo = ttk.Combobox(form, textvariable=self.call_sub,
                                       width=30, state="readonly")
        self.call_combo.grid(row=0, column=1, padx=(6, 14))
        ttk.Label(form, text="Қай нөмірге:").grid(row=0, column=2)
        ttk.Entry(form, textvariable=self.call_dest, width=16).grid(
            row=0, column=3, padx=(6, 14))
        ttk.Label(form, text="Ұзақтығы, сек:").grid(row=0, column=4)
        ttk.Entry(form, textvariable=self.call_sec, width=6).grid(
            row=0, column=5, padx=(6, 14))
        ttk.Button(form, text="Тіркеу", style="Accent.TButton",
                   command=self.add_call).grid(row=0, column=6)
        frame, self.call_tree = self.make_tree(
            tab, ("№", "Күні мен уақыты", "Абонент", "Қай нөмірге",
                  "Ұзақтығы", "Құны, тг"), (45, 135, 255, 140, 90, 80),
            height=13)
        frame.pack(fill="both", expand=True)

    def load_calls(self):
        self.call_combo["values"] = self.subscriber_choices()
        rows = self.db.execute(
            "SELECT c.id, c.call_date, s.full_name, c.destination, "
            "c.duration_sec, c.cost FROM calls c "
            "JOIN subscribers s ON s.id = c.subscriber_id "
            "ORDER BY c.call_date DESC").fetchall()
        self.fill(self.call_tree, [
            (i, d, n, dest, f"{sec // 60}:{sec % 60:02d}", cost)
            for i, d, n, dest, sec, cost in rows])

    def add_call(self):
        if not (self.call_sub.get() and self.call_dest.get().strip()
                and self.call_sec.get().isdigit()
                and int(self.call_sec.get()) > 0):
            return messagebox.showerror(
                "Қате", "Абонентті, нөмірді және ұзақтығын (сек) енгізіңіз.")
        sid = int(self.call_sub.get().split(" · ")[0])
        seconds = int(self.call_sec.get())
        tariff = self.db.execute(
            "SELECT t.name FROM subscribers s JOIN tariffs t "
            "ON t.id = s.tariff_id WHERE s.id = ?", (sid,)).fetchone()[0]
        cost = round(seconds * 0.2) if tariff == "Мини" else 0  # шартты ереже
        stamp = self.today() + " " + time.strftime("%H:%M")
        self.db.execute(
            "INSERT INTO calls (subscriber_id, call_date, duration_sec, "
            "destination, cost) VALUES (?, ?, ?, ?, ?)",
            (sid, stamp, seconds, self.call_dest.get().strip(), cost))
        self.db.commit()
        self.call_dest.set("")
        self.call_sec.set("")
        self.refresh_all()

    # ---------- 4-қойынды: есептер ----------
    def build_reports_tab(self):
        tab = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(tab, text="Есептер")
        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        self.report = tk.StringVar(value=REPORTS[0][0])
        ttk.Label(bar, text="Есепті таңдаңыз:").pack(side="left")
        combo = ttk.Combobox(bar, textvariable=self.report, width=48,
                             state="readonly",
                             values=[title for title, _ in REPORTS])
        combo.pack(side="left", padx=8)
        combo.bind("<<ComboboxSelected>>", lambda e: self.run_report())
        ttk.Button(bar, text="Орындау", style="Accent.TButton",
                   command=self.run_report).pack(side="left")
        ttk.Button(bar, text="CSV-ге сақтау",
                   command=self.export_csv).pack(side="right")
        ttk.Label(tab, text="SQL-сұратым:").pack(anchor="w", pady=(10, 2))
        self.sql_box = tk.Text(tab, height=4, wrap="word", bg="#f6f8fa",
                               relief="flat", padx=8, pady=6,
                               font="TkFixedFont")
        self.sql_box.pack(fill="x")
        ttk.Label(tab, text="Нәтиже:").pack(anchor="w", pady=(10, 2))
        self.rep_holder = ttk.Frame(tab)
        self.rep_holder.pack(fill="both", expand=True)
        self.rep_tree = None
        self.rep_info = tk.StringVar()
        ttk.Label(tab, textvariable=self.rep_info).pack(anchor="e", pady=4)
        self.run_report()

    def run_report(self):
        sql = dict(REPORTS)[self.report.get()]
        self.sql_box.configure(state="normal")
        self.sql_box.delete("1.0", "end")
        self.sql_box.insert("1.0", sql)
        self.sql_box.configure(state="disabled")
        cursor = self.db.execute(sql)
        self.rep_columns = [d[0] for d in cursor.description]
        self.rep_rows = cursor.fetchall()
        for child in self.rep_holder.winfo_children():
            child.destroy()
        frame, self.rep_tree = self.make_tree(
            self.rep_holder, self.rep_columns,
            [max(110, 860 // len(self.rep_columns))] * len(self.rep_columns),
            height=9)
        frame.pack(fill="both", expand=True)
        self.fill(self.rep_tree, self.rep_rows)
        self.rep_info.set(f"Табылған жолдар: {len(self.rep_rows)}")

    def export_csv(self):
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                                            filetypes=[("CSV", "*.csv")])
        if path:
            with open(path, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.writer(file, delimiter=";")
                writer.writerow(self.rep_columns)
                writer.writerows(self.rep_rows)
            messagebox.showinfo("Дайын", f"Есеп сақталды:\n{path}")


if __name__ == "__main__":
    App().mainloop()
