"""Desktop GUI on plain tkinter/ttk (CustomTkinter was too slow)."""
from __future__ import annotations

import asyncio
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from app.avito_feed_converter import (
    config_from_env,
    convert_with_mapping,
    write_xml,
)
from app.gui.avito_automap import AutomapSession, start_automap_thread
from app.gui.category_assist import (
    analyze_mapping_gaps,
    autofill_fields,
    build_complete_mapping,
    clear_fields_caches,
    save_all_from_suggestions,
    save_all_complete_from_suggestions,
    suggest_categories,
)
from app.gui.settings_store import (
    SETTING_KEYS,
    SETTINGS_PATH,
    load_settings,
    save_settings,
)
from app.gui.mapping_store import (
    MAPPING_PATH,
    get_category,
    get_entry,
    load_mapping,
    set_category,
)
from app.gui.products import (
    FEED_OUTPUT_PATH,
    ROOT,
    avito_leaf_catalog,
    import_catalog,
    load_products_cache,
    load_products_meta,
)
from app.gui.theme import (
    TREE_TAGS,
    apply_theme,
    style_canvas,
    style_listbox,
    style_paned,
    style_text,
)

SELLER_ITEMS_OUTPUT = ROOT / "output" / "avito_seller_items.xlsx"

CATEGORY_RESULT_LIMIT = 80
SUGGEST_LIMIT = 8
LIST_SEARCH_DEBOUNCE_MS = 180


class MappingApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Turistore → Avito")
        self.geometry("1280x820")
        self.minsize(1024, 700)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.products: list[dict] = load_products_cache()
        self.filtered: list[dict] = list(self.products)
        self.mapping = load_mapping()
        self.catalog = avito_leaf_catalog()
        self.catalog_by_label = {item["label"]: item for item in self.catalog}
        self.catalog_by_slug = {item["slug"]: item for item in self.catalog if item.get("slug")}
        self.selected_index: int | None = None
        self.selected_category: str = ""
        self.selected_slug: str = ""
        self.field_vars: dict[str, tk.StringVar] = {}
        self._category_filter_hits: list[dict] = []
        self._suggest_hits: list[dict] = []
        self._automap_session: AutomapSession | None = None
        self._automap_thread = None
        self._list_refresh_after: str | None = None
        self._csv_import_busy = False
        self._incomplete_cache: dict[str, dict] = {}
        self._gaps_ready = False
        self._gap_preload_gen = 0
        self._closing = False

        self.search_var = tk.StringVar()
        self.only_unmapped = tk.BooleanVar(value=False)
        self.only_incomplete_fields = tk.BooleanVar(value=False)
        self.suggest_only_unmapped = tk.BooleanVar(value=True)
        self.category_search_var = tk.StringVar()
        self.automap_browsers_var = tk.StringVar(value="5")
        self.automap_limit_var = tk.StringVar(value="")
        self.automap_only_unmapped = tk.BooleanVar(value=True)
        self.automap_headless = tk.BooleanVar(value=False)
        self.feed_require_complete = tk.BooleanVar(value=False)
        self.env_vars: dict[str, tk.StringVar] = {
            key: tk.StringVar(value="") for key in SETTING_KEYS
        }
        self.seller_export_active_only = tk.BooleanVar(value=True)
        self._seller_export_busy = False
        self.catalogs_skip_existing = tk.BooleanVar(value=True)
        self._catalogs_busy = False

        self._build()
        self._apply_window_icon()
        self.after(30, self._bootstrap_ui)

    def _apply_window_icon(self) -> None:
        from app.paths import RESOURCE_ROOT, ROOT

        candidates = [
            ROOT / "assets" / "icon.ico",
            RESOURCE_ROOT / "assets" / "icon.ico",
            ROOT / "assets" / "icon.png",
            RESOURCE_ROOT / "assets" / "icon.png",
        ]
        for path in candidates:
            if not path.exists():
                continue
            try:
                if path.suffix.lower() == ".ico":
                    self.iconbitmap(default=str(path))
                else:
                    self._icon_image = tk.PhotoImage(file=str(path))
                    self.iconphoto(True, self._icon_image)
                return
            except Exception:  # noqa: BLE001
                continue

    def _on_close(self) -> None:
        self._closing = True
        self._gap_preload_gen += 1
        try:
            self.destroy()
        except Exception:  # noqa: BLE001
            pass

    def _bootstrap_ui(self) -> None:
        if self._closing:
            return
        self._refresh_list()
        self._refresh_category_results()
        self._update_status_cheap()
        self._start_gap_preload()

    def _build(self) -> None:
        self._theme = apply_theme(self)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        header = ttk.Frame(self, style="Header.TFrame")
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="Turistore → Avito", style="HeaderBrand.TLabel").grid(
            row=0, column=0, sticky="w", padx=16, pady=(12, 2)
        )
        ttk.Label(
            header,
            text="Каталог InSales · маппинг категорий · фид автозагрузки",
            style="HeaderMuted.TLabel",
        ).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 12))

        body = ttk.Frame(self)
        body.grid(row=1, column=0, sticky="nsew", padx=10, pady=(10, 0))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        nb = ttk.Notebook(body)
        nb.grid(row=0, column=0, sticky="nsew")

        tab_upload = ttk.Frame(nb, style="Surface.TFrame", padding=16)
        tab_map = ttk.Frame(nb, style="Surface.TFrame", padding=8)
        tab_auto = ttk.Frame(nb, style="Surface.TFrame", padding=16)
        tab_settings = ttk.Frame(nb, style="Surface.TFrame", padding=16)
        nb.add(tab_upload, text="  Каталог  ")
        nb.add(tab_map, text="  Маппинг  ")
        nb.add(tab_auto, text="  Автомаппинг  ")
        nb.add(tab_settings, text="  Настройки  ")

        self._build_upload_tab(tab_upload)
        self._build_mapping_tab(tab_map)
        self._build_automap_tab(tab_auto)
        self._build_settings_tab(tab_settings)

        status_bar = ttk.Frame(self, style="Status.TFrame")
        status_bar.grid(row=2, column=0, sticky="ew")
        status_bar.columnconfigure(0, weight=1)
        self.status = ttk.Label(status_bar, text="Готово", style="Status.TLabel", anchor="w")
        self.status.grid(row=0, column=0, sticky="ew")

    def _build_upload_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(5, weight=1)

        ttk.Label(
            parent,
            text="Загрузка каталога",
            style="Title.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 4))
        ttk.Label(
            parent,
            text=(
                "CSV или Excel → маппинг категорий → «Сформировать фид» → "
                f"{FEED_OUTPUT_PATH.name}"
            ),
            style="Muted.TLabel",
            wraplength=900,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(0, 14))

        card = ttk.LabelFrame(parent, text="Действия")
        card.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        card.columnconfigure(0, weight=1)

        btn_row = ttk.Frame(card, style="Surface.TFrame")
        btn_row.grid(row=0, column=0, sticky="w")
        self.upload_csv_btn = ttk.Button(
            btn_row,
            text="Выбрать CSV / XLSX…",
            style="Accent.TButton",
            command=self._pick_csv,
        )
        self.upload_csv_btn.pack(side="left", padx=(0, 8))
        self.reload_cache_btn = ttk.Button(
            btn_row, text="Перезагрузить кэш", command=self._reload_cache
        )
        self.reload_cache_btn.pack(side="left", padx=(0, 8))
        self.build_feed_btn = ttk.Button(
            btn_row,
            text="Сформировать фид",
            style="Accent.TButton",
            command=self._build_feed,
        )
        self.build_feed_btn.pack(side="left")

        ttk.Checkbutton(
            card,
            text="Только с полными обязательными полями",
            variable=self.feed_require_complete,
            style="Surface.TCheckbutton",
        ).grid(row=1, column=0, sticky="w", pady=(10, 0))

        catalogs = ttk.LabelFrame(parent, text="Каталоги Avito (поля категорий)")
        catalogs.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        catalogs.columnconfigure(0, weight=1)
        ttk.Label(
            catalogs,
            text=(
                "Скачать дерево категорий и все схемы полей "
                "(файлы data/avito_fields_*.json, например avito_fields_3d_pechat.json). "
                "Нужны Client ID / Secret на вкладке «Настройки»."
            ),
            style="Muted.TLabel",
            wraplength=900,
            justify="left",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))
        cat_row = ttk.Frame(catalogs, style="Surface.TFrame")
        cat_row.grid(row=1, column=0, sticky="w")
        ttk.Checkbutton(
            cat_row,
            text="Пропускать уже скачанные",
            variable=self.catalogs_skip_existing,
            style="Surface.TCheckbutton",
        ).pack(side="left", padx=(0, 12))
        self.catalogs_btn = ttk.Button(
            cat_row,
            text="Скачать все каталоги…",
            style="Accent.TButton",
            command=self._download_avito_catalogs,
        )
        self.catalogs_btn.pack(side="left")
        self.catalogs_status = ttk.Label(catalogs, text="", style="Muted.TLabel")
        self.catalogs_status.grid(row=2, column=0, sticky="w", pady=(8, 0))

        self.upload_info = tk.Text(parent, height=14, wrap="word")
        style_text(self.upload_info)
        self.upload_info.grid(row=5, column=0, sticky="nsew", pady=(0, 4))
        self.upload_info.insert(
            "1.0",
            f"Файл маппинга:\n{MAPPING_PATH}\n\n"
            f"Категорий Avito (листья): {len(self.catalog)}\n\n"
            f"Фид: {FEED_OUTPUT_PATH}\n\n"
            "Товары пока не загружены. Выберите CSV/XLSX.",
        )
        self.upload_info.configure(state="disabled")

    def _build_mapping_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)

        # tk.PanedWindow: minsize works reliably; ttk often collapses the left pane.
        paned = tk.PanedWindow(parent, orient=tk.HORIZONTAL)
        style_paned(paned)
        paned.grid(row=0, column=0, sticky="nsew")
        self.map_paned = paned

        left = ttk.Frame(paned, style="Surface.TFrame", padding=(8, 8, 4, 8))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)

        left_head = ttk.Frame(left, style="Surface.TFrame")
        left_head.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        left_head.columnconfigure(0, weight=1)

        ttk.Label(left_head, text="Товары", style="Subtitle.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 6)
        )
        search = ttk.Entry(left_head, textvariable=self.search_var)
        search.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self.search_var.trace_add("write", lambda *_: self._schedule_refresh_list())

        filters = ttk.Frame(left_head, style="Surface.TFrame")
        filters.grid(row=2, column=0, sticky="w")
        ttk.Checkbutton(
            filters,
            text="Без категории",
            variable=self.only_unmapped,
            command=self._refresh_list,
            style="Surface.TCheckbutton",
        ).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(
            filters,
            text="Не хватает обязательных полей",
            variable=self.only_incomplete_fields,
            command=self._refresh_list,
            style="Surface.TCheckbutton",
        ).pack(side="left")

        list_wrap = ttk.Frame(left, style="Surface.TFrame")
        list_wrap.grid(row=1, column=0, sticky="nsew")
        list_wrap.columnconfigure(0, weight=1)
        list_wrap.rowconfigure(1, weight=1)

        self.list_count_label = ttk.Label(list_wrap, text="", style="Muted.TLabel")
        self.list_count_label.grid(row=0, column=0, sticky="w", pady=(0, 4))

        cols = ("name", "status")
        self.product_tree = ttk.Treeview(
            list_wrap,
            columns=cols,
            show="headings",
            selectmode="browse",
        )
        self.product_tree.heading("name", text="Название")
        self.product_tree.heading("status", text="Статус")
        self.product_tree.column("name", width=160, stretch=True, minwidth=100)
        self.product_tree.column("status", width=120, stretch=True, minwidth=80)
        yscroll = ttk.Scrollbar(list_wrap, orient="vertical", command=self.product_tree.yview)
        self.product_tree.configure(yscrollcommand=yscroll.set)
        self.product_tree.grid(row=1, column=0, sticky="nsew")
        yscroll.grid(row=1, column=1, sticky="ns")
        self.product_tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        for tag, opts in TREE_TAGS.items():
            self.product_tree.tag_configure(tag, **opts)

        # Right detail panel with scrollbar
        right_outer = ttk.Frame(paned, style="Surface.TFrame", padding=(4, 8, 8, 8))
        right_outer.columnconfigure(0, weight=1)
        right_outer.rowconfigure(0, weight=1)

        self.right_canvas = tk.Canvas(right_outer)
        style_canvas(self.right_canvas)
        scroll = ttk.Scrollbar(right_outer, orient="vertical", command=self.right_canvas.yview)
        self.right_panel = ttk.Frame(self.right_canvas, style="Surface.TFrame", padding=(4, 0))
        self.right_panel.bind(
            "<Configure>",
            lambda e: self.right_canvas.configure(scrollregion=self.right_canvas.bbox("all")),
        )
        self._right_canvas_window = self.right_canvas.create_window(
            (0, 0), window=self.right_panel, anchor="nw"
        )
        self.right_canvas.configure(yscrollcommand=scroll.set)
        self.right_canvas.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        self.right_panel.columnconfigure(0, weight=1)

        def _sync_right_width(event: tk.Event) -> None:  # type: ignore[type-arg]
            self.right_canvas.itemconfigure(self._right_canvas_window, width=max(event.width, 1))

        self.right_canvas.bind("<Configure>", _sync_right_width)
        self._setup_right_panel_wheel()

        paned.add(left, minsize=240, stretch="always", width=320)
        paned.add(right_outer, minsize=420, stretch="always")
        self._map_sash_ready = False
        paned.bind("<Configure>", self._on_map_paned_configure)

        right = self.right_panel
        self.detail_title = ttk.Label(
            right,
            text="Выберите товар слева",
            style="Subtitle.TLabel",
            wraplength=720,
        )
        self.detail_title.grid(row=0, column=0, sticky="ew", pady=(4, 4))
        self.detail_meta = ttk.Label(
            right, text="", style="Muted.TLabel", justify="left", wraplength=720
        )
        self.detail_meta.grid(row=1, column=0, sticky="ew", pady=(0, 10))

        suggest_head = ttk.Frame(right, style="Surface.TFrame")
        suggest_head.grid(row=2, column=0, sticky="ew", pady=(4, 2))
        suggest_head.columnconfigure(0, weight=1)
        ttk.Label(
            suggest_head, text="Автоподсказки категорий", style="Subtitle.TLabel"
        ).grid(row=0, column=0, sticky="w")
        ttk.Checkbutton(
            suggest_head,
            text="Только без категории",
            variable=self.suggest_only_unmapped,
            command=self._on_suggest_filter_toggle,
            style="Surface.TCheckbutton",
        ).grid(row=0, column=1, sticky="e")

        self.suggest_list = tk.Listbox(right, height=6, exportselection=False)
        style_listbox(self.suggest_list)
        self.suggest_list.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        self.suggest_list.bind("<<ListboxSelect>>", self._on_suggest_select)

        ttk.Label(right, text="Категория Avito", style="Subtitle.TLabel").grid(
            row=4, column=0, sticky="w", pady=(4, 2)
        )
        self.selected_category_label = ttk.Label(
            right,
            text="Не выбрана",
            style="Muted.TLabel",
            wraplength=700,
            justify="left",
        )
        self.selected_category_label.grid(row=5, column=0, sticky="ew", pady=(0, 4))

        ttk.Entry(right, textvariable=self.category_search_var).grid(
            row=6, column=0, sticky="ew", pady=(0, 4)
        )
        self.category_search_var.trace_add("write", lambda *_: self._refresh_category_results())
        self.category_hits_label = ttk.Label(right, text="", style="Muted.TLabel")
        self.category_hits_label.grid(row=7, column=0, sticky="w")

        self.category_list = tk.Listbox(right, height=8, exportselection=False)
        style_listbox(self.category_list)
        self.category_list.grid(row=8, column=0, sticky="ew", pady=(0, 10))
        self.category_list.bind("<<ListboxSelect>>", self._on_category_select)

        ttk.Label(right, text="Обязательные поля", style="Subtitle.TLabel").grid(
            row=9, column=0, sticky="w", pady=(8, 2)
        )
        self.fields_hint = ttk.Label(
            right,
            text="Выберите категорию — появятся обязательные теги.",
            style="Muted.TLabel",
            wraplength=700,
            justify="left",
        )
        self.fields_hint.grid(row=10, column=0, sticky="ew", pady=(0, 4))
        self.fields_frame = ttk.Frame(right, style="Surface.TFrame")
        self.fields_frame.grid(row=11, column=0, sticky="ew", pady=(0, 8))
        self.fields_frame.columnconfigure(1, weight=1)

        self.detail_extra = tk.Text(right, height=5, wrap="word")
        style_text(self.detail_extra)
        self.detail_extra.grid(row=12, column=0, sticky="ew", pady=(0, 10))
        self.detail_extra.insert("1.0", "WB / OZON появятся после выбора товара.")
        self.detail_extra.configure(state="disabled")

        actions = ttk.Frame(right, style="Surface.TFrame")
        actions.grid(row=13, column=0, sticky="ew", pady=(0, 16))
        ttk.Button(
            actions,
            text="Сохранить",
            style="Accent.TButton",
            command=self._save_category,
        ).pack(side="left", padx=(0, 8))
        ttk.Button(
            actions,
            text="Сохранить все с полями какие есть",
            command=self._save_all_complete,
        ).pack(side="left", padx=(0, 8))
        ttk.Button(
            actions, text="Очистить", style="Ghost.TButton", command=self._clear_category
        ).pack(side="left")
    def _on_map_paned_configure(self, event: tk.Event) -> None:  # type: ignore[type-arg]
        if event.widget is not self.map_paned or self._map_sash_ready:
            return
        width = int(event.width or 0)
        if width < 600:
            return
        self._map_sash_ready = True
        self._set_map_sash(0.30)

    def _set_map_sash(self, left_ratio: float) -> None:
        try:
            width = max(self.map_paned.winfo_width(), 1)
            if width < 600:
                return
            pos = max(240, min(int(width * left_ratio), width - 420))
            self.map_paned.sash_place(0, pos, 0)
        except Exception:  # noqa: BLE001
            try:
                self.map_paned.sashpos(0, max(240, int(self.map_paned.winfo_width() * left_ratio)))
            except Exception:  # noqa: BLE001
                pass

    def _pointer_over_right_panel(self) -> bool:
        try:
            x, y = self.winfo_pointerxy()
            widget = self.winfo_containing(x, y)
        except Exception:  # noqa: BLE001
            return False
        while widget is not None:
            if widget in {self.right_canvas, self.right_panel}:
                return True
            widget = getattr(widget, "master", None)
        return False

    def _setup_right_panel_wheel(self) -> None:
        native_scroll = {"Listbox", "Text", "Treeview"}

        def _scroll(event: tk.Event) -> str | None:  # type: ignore[type-arg]
            if not self._pointer_over_right_panel():
                return None
            try:
                under = self.winfo_containing(self.winfo_pointerx(), self.winfo_pointery())
                if under is not None and under.winfo_class() in native_scroll:
                    return None
            except Exception:  # noqa: BLE001
                pass
            # Linux X11
            if getattr(event, "num", None) == 4:
                self.right_canvas.yview_scroll(-3, "units")
                return "break"
            if getattr(event, "num", None) == 5:
                self.right_canvas.yview_scroll(3, "units")
                return "break"
            # Windows / macOS / some Linux
            delta = getattr(event, "delta", 0) or 0
            if delta:
                step = -1 if delta > 0 else 1
                if abs(delta) >= 120:
                    step = int(-delta / 120)
                self.right_canvas.yview_scroll(step, "units")
                return "break"
            return None

        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind_all(seq, _scroll, add="+")

    def _build_automap_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(4, weight=1)

        ttk.Label(
            parent,
            text="Автомаппинг через Avito",
            style="Title.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 4))
        ttk.Label(
            parent,
            text="Параллельные браузеры подбирают категории по названиям товаров.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(0, 12))

        controls = ttk.LabelFrame(parent, text="Параметры")
        controls.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        inner = ttk.Frame(controls, style="Surface.TFrame")
        inner.pack(fill="x")
        ttk.Label(inner, text="Браузеров:", style="Surface.TLabel").pack(side="left")
        ttk.Entry(inner, textvariable=self.automap_browsers_var, width=5).pack(
            side="left", padx=(4, 12)
        )
        ttk.Label(inner, text="Лимит:", style="Surface.TLabel").pack(side="left")
        ttk.Entry(inner, textvariable=self.automap_limit_var, width=8).pack(
            side="left", padx=(4, 12)
        )
        ttk.Checkbutton(
            inner,
            text="Только без категории",
            variable=self.automap_only_unmapped,
            style="Surface.TCheckbutton",
        ).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(
            inner,
            text="Headless",
            variable=self.automap_headless,
            style="Surface.TCheckbutton",
        ).pack(side="left", padx=(0, 12))
        self.automap_start_btn = ttk.Button(
            inner, text="Старт", style="Accent.TButton", command=self._start_automap
        )
        self.automap_start_btn.pack(side="left", padx=(0, 8))
        self.automap_stop_btn = ttk.Button(
            inner, text="Стоп", command=self._stop_automap, state="disabled"
        )
        self.automap_stop_btn.pack(side="left")

        self.automap_stats_label = ttk.Label(parent, text="Не запущено", style="Muted.TLabel")
        self.automap_stats_label.grid(row=3, column=0, sticky="w", pady=(0, 6))

        self.automap_log = tk.Text(parent, wrap="word")
        style_text(self.automap_log, mono=True)
        self.automap_log.grid(row=4, column=0, sticky="nsew")

    def _build_settings_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(1, weight=1)
        parent.rowconfigure(5, weight=1)

        ttk.Label(parent, text="Настройки Avito", style="Title.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 4)
        )
        ttk.Label(
            parent,
            text=f"Состояние: {SETTINGS_PATH}",
            style="Muted.TLabel",
            wraplength=900,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 14))

        form = ttk.LabelFrame(parent, text="Учётные данные и фид")
        form.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        form.columnconfigure(1, weight=1)

        labels = {
            "AVITO_CLIENT_ID": "Client ID",
            "AVITO_CLIENT_SECRET": "Client Secret",
            "AVITO_FEED_ADDRESS": "Адрес в фиде",
            "AVITO_FEED_PHONE": "Телефон в фиде",
            "AVITO_FEED_URL": "URL фида",
            "AVITO_FEED_NAME": "Имя фида",
            "AVITO_REPORT_EMAIL": "Email отчётов",
        }
        for i, key in enumerate(SETTING_KEYS):
            ttk.Label(form, text=labels.get(key, key), style="Surface.TLabel").grid(
                row=i, column=0, sticky="w", padx=(0, 12), pady=4
            )
            show = "*" if key == "AVITO_CLIENT_SECRET" else ""
            ttk.Entry(form, textvariable=self.env_vars[key], show=show).grid(
                row=i, column=1, sticky="ew", pady=4
            )

        btn_row = ttk.Frame(form, style="Surface.TFrame")
        btn_row.grid(row=len(SETTING_KEYS), column=0, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Button(
            btn_row,
            text="Сохранить",
            style="Accent.TButton",
            command=self._save_env_settings,
        ).pack(side="left", padx=(0, 8))
        ttk.Button(btn_row, text="Перечитать", command=self._load_env_settings).pack(
            side="left"
        )

        export_box = ttk.LabelFrame(parent, text="Объявления продавца")
        export_box.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        export_box.columnconfigure(0, weight=1)
        ttk.Label(
            export_box,
            text=(
                "Скачать через API список объявлений кабинета в Excel. "
                f"По умолчанию: {SELLER_ITEMS_OUTPUT.name}"
            ),
            style="Muted.TLabel",
            wraplength=900,
            justify="left",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))
        export_btns = ttk.Frame(export_box, style="Surface.TFrame")
        export_btns.grid(row=1, column=0, sticky="w")
        ttk.Checkbutton(
            export_btns,
            text="Только активные (продаются)",
            variable=self.seller_export_active_only,
            style="Surface.TCheckbutton",
        ).pack(side="left", padx=(0, 12))
        self.seller_export_btn = ttk.Button(
            export_btns,
            text="Скачать в Excel…",
            style="Accent.TButton",
            command=self._export_seller_items,
        )
        self.seller_export_btn.pack(side="left")

        self.settings_info = tk.Text(parent, height=10, wrap="word")
        style_text(self.settings_info)
        self.settings_info.grid(row=5, column=0, columnspan=2, sticky="nsew")
        self.settings_info.insert(
            "1.0",
            "Заполните Client ID / Secret и нажмите «Сохранить».\n"
            "Затем можно выгрузить объявления продавца в Excel.",
        )
        self.settings_info.configure(state="disabled")
        self._load_env_settings()

    def _set_settings_info(self, text: str) -> None:
        self.settings_info.configure(state="normal")
        self.settings_info.delete("1.0", "end")
        self.settings_info.insert("1.0", text)
        self.settings_info.configure(state="disabled")

    def _load_env_settings(self) -> None:
        values = load_settings()
        for key, var in self.env_vars.items():
            var.set(values.get(key, ""))
        filled = sum(1 for k in SETTING_KEYS if values.get(k))
        self._set_settings_info(
            f"Загружено из {SETTINGS_PATH}\n"
            f"Заполнено полей: {filled}/{len(SETTING_KEYS)}"
        )

    def _save_env_settings(self) -> None:
        values = {key: var.get().strip() for key, var in self.env_vars.items()}
        try:
            path = save_settings(values)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Ошибка сохранения", str(exc))
            return
        self._set_settings_info(f"Состояние сохранено: {path}")
        messagebox.showinfo("Сохранено", f"Настройки записаны в\n{path}")

    def _export_seller_items(self) -> None:
        if self._seller_export_busy:
            return
        values = {key: var.get().strip() for key, var in self.env_vars.items()}
        client_id = values.get("AVITO_CLIENT_ID", "")
        client_secret = values.get("AVITO_CLIENT_SECRET", "")
        if not client_id or not client_secret:
            messagebox.showwarning(
                "Нет ключей",
                "Укажите Client ID и Client Secret и нажмите «Сохранить».",
            )
            return

        out_xlsx = filedialog.asksaveasfilename(
            title="Куда сохранить объявления (Excel)",
            defaultextension=".xlsx",
            initialfile=SELLER_ITEMS_OUTPUT.name,
            initialdir=str(SELLER_ITEMS_OUTPUT.parent),
            filetypes=[("Excel", "*.xlsx"), ("Все файлы", "*.*")],
        )
        if not out_xlsx:
            return
        out_path = Path(out_xlsx)
        active_only = bool(self.seller_export_active_only.get())

        self._seller_export_busy = True
        self.seller_export_btn.configure(state="disabled", text="Загрузка…")
        self.status.configure(text="Скачиваю объявления продавца с Avito…")
        self._set_settings_info("Запрос к Avito API…")

        def work() -> None:
            error: Exception | None = None
            written = out_path
            total = 0
            kept = 0
            used_all_fallback = False
            try:
                import pandas as pd

                from app.avito_api_client import AvitoApiClient
                from app.avito_oauth import get_client_credentials_token

                token_data = get_client_credentials_token(client_id, client_secret)
                access = str(token_data.get("access_token") or "")
                if not access:
                    raise RuntimeError("Пустой access_token от Avito")
                client = AvitoApiClient(
                    access,
                    client_id=client_id,
                    client_secret=client_secret,
                )

                async def fetch() -> list[dict]:
                    return list(await client.get_all_items(max_pages=100) or [])

                all_items = asyncio.run(fetch())
                total = len(all_items)

                def _status_text(item: dict) -> str:
                    st = item.get("status")
                    if isinstance(st, dict):
                        return str(
                            st.get("status") or st.get("id") or st.get("value") or ""
                        )
                    return str(st or "")

                if active_only:
                    active_tokens = {
                        "active",
                        "activated",
                        "published",
                        "alive",
                        "продается",
                        "продаётся",
                    }
                    items = [
                        it
                        for it in all_items
                        if _status_text(it).casefold() in active_tokens
                    ]
                    if not items and all_items:
                        items = all_items
                        used_all_fallback = True
                else:
                    items = all_items
                kept = len(items)

                rows: list[dict[str, Any]] = []
                for it in items:
                    cat = it.get("category")
                    if isinstance(cat, dict):
                        cat = cat.get("name") or cat.get("id") or ""
                    addr = it.get("address")
                    if isinstance(addr, dict):
                        addr = addr.get("full_address") or addr.get("name") or ""
                    price = it.get("price")
                    if isinstance(price, dict):
                        price = price.get("value") or price.get("string") or ""
                    rows.append(
                        {
                            "id": it.get("id") or "",
                            "title": it.get("title") or "",
                            "price": price,
                            "status": _status_text(it),
                            "url": it.get("url") or it.get("uri") or "",
                            "category": cat or "",
                            "address": addr or "",
                        }
                    )

                written.parent.mkdir(parents=True, exist_ok=True)
                df = pd.DataFrame(
                    rows,
                    columns=[
                        "id",
                        "title",
                        "price",
                        "status",
                        "url",
                        "category",
                        "address",
                    ],
                )
                with pd.ExcelWriter(written, engine="openpyxl") as writer:
                    df.to_excel(writer, sheet_name="Объявления", index=False)
                    meta = pd.DataFrame(
                        [
                            {"key": "total_fetched", "value": total},
                            {"key": "written", "value": kept},
                            {"key": "active_only", "value": active_only},
                            {
                                "key": "active_filter_fallback_all",
                                "value": used_all_fallback,
                            },
                        ]
                    )
                    meta.to_excel(writer, sheet_name="meta", index=False)
            except Exception as exc:  # noqa: BLE001
                error = exc

            def done() -> None:
                self._seller_export_busy = False
                self.seller_export_btn.configure(state="normal", text="Скачать в Excel…")
                if error is not None:
                    messagebox.showerror("Ошибка выгрузки", str(error))
                    self.status.configure(text="Ошибка выгрузки объявлений")
                    self._set_settings_info(f"Ошибка: {error}")
                    return
                self.status.configure(text=f"Объявления: {kept} → {written.name}")
                note = ""
                if used_all_fallback:
                    note = (
                        "\nФильтр «только активные» не сработал по статусу API — "
                        "записаны все скачанные."
                    )
                info = (
                    f"Скачано с Avito: {total}\n"
                    f"Записано в Excel: {kept}"
                    + (
                        " (фильтр: только активные)"
                        if active_only and not used_all_fallback
                        else ""
                    )
                    + note
                    + f"\nФайл: {written}"
                )
                self._set_settings_info(info)
                messagebox.showinfo("Готово", info)

            self.after(0, done)

        threading.Thread(target=work, daemon=True, name="export-seller-items").start()

    # --- core helpers ---

    def _automap_log_line(self, message: str) -> None:
        def _append() -> None:
            self.automap_log.insert("end", message.rstrip() + "\n")
            self.automap_log.see("end")

        self.after(0, _append)

    def _automap_products_queue(self) -> list[dict]:
        only_unmapped = bool(self.automap_only_unmapped.get())
        items: list[dict] = []
        for product in self.products:
            name = (product.get("name") or "").strip()
            if not name:
                continue
            if only_unmapped and self._mapped_category(name):
                continue
            items.append(product)
        limit_raw = (self.automap_limit_var.get() or "").strip()
        if limit_raw.isdigit():
            items = items[: max(0, int(limit_raw))]
        return items

    def _start_automap(self) -> None:
        if self._automap_thread and self._automap_thread.is_alive():
            messagebox.showwarning("Уже запущено", "Автомаппинг уже выполняется.")
            return
        if not self.products:
            messagebox.showwarning("Нет товаров", "Сначала загрузите каталог.")
            return
        try:
            browsers = int((self.automap_browsers_var.get() or "5").strip())
        except ValueError:
            browsers = 5
        browsers = max(1, min(browsers, 10))

        self._automap_session = AutomapSession()
        self.automap_start_btn.configure(state="disabled")
        self.automap_stop_btn.configure(state="normal")
        self._automap_log_line("=" * 60)
        self._automap_log_line("Старт автомаппинга…")

        self.automap_stats_label.configure(text="Локальное сохранение полных…")
        local = save_all_complete_from_suggestions(
            self.products, self.catalog, skip_existing=True
        )
        self.mapping = load_mapping()
        self._invalidate_incomplete_cache()
        self._refresh_list()
        self._update_status_cheap()
        self._start_gap_preload()
        self._automap_log_line(
            f"Локально сохранено полных: {local['saved']} "
            f"(пропуск {local['skipped']}, неполных {local['incomplete']})"
        )

        queue = self._automap_products_queue()
        if not queue:
            self.automap_start_btn.configure(state="normal")
            self.automap_stop_btn.configure(state="disabled")
            self.automap_stats_label.configure(
                text=f"Готово локально: сохранено {local['saved']}, в браузеры 0"
            )
            if local["saved"]:
                self._automap_log_line("Браузеры не нужны — полные уже сохранены.")
            else:
                self._automap_log_line("Нечего мапить в браузерах (пустая очередь).")
                messagebox.showinfo(
                    "Нечего мапить",
                    f"Локально сохранено полных: {local['saved']}\n"
                    "Нет товаров без категории для браузеров.",
                )
            return

        self.automap_stats_label.configure(
            text=f"В браузеры: {len(queue)} · локально уже {local['saved']}"
        )
        self._automap_log_line(f"В браузеры: {len(queue)} товаров, браузеров={browsers}")

        def on_result(payload: dict) -> None:
            session = self._automap_session
            if not session:
                return

            def _ui() -> None:
                st = session.stats
                self.automap_stats_label.configure(
                    text=f"Готово {st.done}/{st.total}  ·  OK {st.ok}  ·  FAIL {st.fail}"
                )
                if payload.get("ok"):
                    self.mapping = load_mapping()
                    self._invalidate_incomplete_cache()

            self.after(0, _ui)

        def on_done(_stats) -> None:
            def _ui() -> None:
                self.automap_start_btn.configure(state="normal")
                self.automap_stop_btn.configure(state="disabled")
                self.mapping = load_mapping()
                self._invalidate_incomplete_cache()
                self._refresh_list()
                self._update_status()
                st = self._automap_session.stats if self._automap_session else _stats
                self.automap_stats_label.configure(
                    text=f"Завершено: OK {st.ok} · FAIL {st.fail} · {st.done}/{st.total}"
                )
                self._automap_log_line("Поток автомаппинга завершён.")
                self._start_gap_preload()

            self.after(0, _ui)

        self._automap_thread = start_automap_thread(
            queue,
            self.catalog,
            browsers=browsers,
            headless=bool(self.automap_headless.get()),
            session=self._automap_session,
            log=self._automap_log_line,
            on_result=on_result,
            on_done=on_done,
        )

    def _stop_automap(self) -> None:
        if self._automap_session:
            self._automap_session.request_stop()
            self._automap_log_line("Запрошена остановка…")
            self.automap_stop_btn.configure(state="disabled")

    def _download_avito_catalogs(self) -> None:
        if self._catalogs_busy:
            return
        values = {key: var.get().strip() for key, var in self.env_vars.items()}
        client_id = values.get("AVITO_CLIENT_ID", "")
        client_secret = values.get("AVITO_CLIENT_SECRET", "")
        if not client_id or not client_secret:
            messagebox.showwarning(
                "Нет ключей",
                "Укажите Client ID и Client Secret на вкладке «Настройки» и сохраните.",
            )
            return
        skip_existing = bool(self.catalogs_skip_existing.get())
        if not messagebox.askyesno(
            "Скачать каталоги Avito",
            "Скачать дерево категорий и схемы полей (avito_fields_*.json)?\n"
            "Это может занять несколько минут.\n\n"
            + (
                "Уже скачанные файлы будут пропущены."
                if skip_existing
                else "Существующие файлы будут перезаписаны."
            ),
        ):
            return

        self._catalogs_busy = True
        self.catalogs_btn.configure(state="disabled", text="Скачивание…")
        self.catalogs_status.configure(text="Авторизация…")
        self.status.configure(text="Скачиваю каталоги Avito…")

        last_ui = {"t": 0.0}

        def on_progress(phase: str = "", **kwargs: Any) -> None:
            import time as _time

            now = _time.time()
            # Throttle UI updates during fields download
            if phase == "fields" and now - last_ui["t"] < 0.35:
                return
            last_ui["t"] = now
            done = kwargs.get("done")
            total = kwargs.get("total")
            stats = kwargs.get("stats") or {}
            message = kwargs.get("message") or ""
            if phase == "fields" and done is not None and total:
                text = (
                    f"Поля: {done}/{total} · "
                    f"ok={stats.get('ok', 0)} "
                    f"skip={stats.get('skip', 0)} "
                    f"err={stats.get('error', 0)}"
                )
            elif message:
                text = str(message)
            else:
                text = phase or "…"

            def _ui() -> None:
                if self._closing:
                    return
                self.catalogs_status.configure(text=text)
                self.status.configure(text=text)

            self.after(0, _ui)

        def work() -> None:
            error: Exception | None = None
            result: dict[str, Any] | None = None
            try:
                from app.fetch_avito_categories import sync_avito_catalogs
                from app.paths import ROOT

                result = sync_avito_catalogs(
                    client_id,
                    client_secret,
                    out_dir=ROOT / "data",
                    workers=6,
                    skip_existing=skip_existing,
                    leaves_only=True,
                    progress_cb=on_progress,
                )
            except Exception as exc:  # noqa: BLE001
                error = exc

            def done() -> None:
                self._catalogs_busy = False
                self.catalogs_btn.configure(
                    state="normal", text="Скачать все каталоги…"
                )
                if error is not None:
                    self.catalogs_status.configure(text=f"Ошибка: {error}")
                    self.status.configure(text="Ошибка скачивания каталогов")
                    messagebox.showerror("Ошибка", str(error))
                    return
                assert result is not None
                clear_fields_caches()
                self.catalog = avito_leaf_catalog()
                self.catalog_by_label = {item["label"]: item for item in self.catalog}
                self.catalog_by_slug = {
                    item["slug"]: item for item in self.catalog if item.get("slug")
                }
                self._refresh_category_results()
                self._incomplete_cache.clear()
                self._gaps_ready = False
                self._start_gap_preload()
                stats = result.get("stats") or {}
                info = (
                    f"Каталоги обновлены.\n"
                    f"Узлов: {result.get('nodes')} · листьев: {result.get('leaves')}\n"
                    f"Скачано полей: ok={stats.get('ok', 0)} "
                    f"skip={stats.get('skip', 0)} err={stats.get('error', 0)}\n"
                    f"Папка: {result.get('fields_dir')}"
                )
                self.catalogs_status.configure(
                    text=(
                        f"Готово: ok={stats.get('ok', 0)} "
                        f"skip={stats.get('skip', 0)} "
                        f"err={stats.get('error', 0)}"
                    )
                )
                self.status.configure(
                    text=f"Каталоги Avito: {result.get('leaves')} листьев"
                )
                self._set_upload_info(info)
                messagebox.showinfo("Готово", info)

            self.after(0, done)

        threading.Thread(
            target=work, daemon=True, name="download-avito-catalogs"
        ).start()

    def _pick_csv(self) -> None:
        if self._csv_import_busy:
            return
        path = filedialog.askopenfilename(
            title="Выберите CSV или Excel InSales",
            filetypes=[
                ("InSales каталог", "*.csv *.xlsx *.xlsm"),
                ("Excel", "*.xlsx *.xlsm"),
                ("CSV", "*.csv"),
                ("Все файлы", "*.*"),
            ],
        )
        if not path:
            return
        self._csv_import_busy = True
        self.upload_csv_btn.configure(state="disabled", text="Загрузка…")
        self.reload_cache_btn.configure(state="disabled")
        self.build_feed_btn.configure(state="disabled")
        self._set_upload_info(f"Читаю каталог…\n{path}\n\nОкно не зависло — подождите.")
        self.status.configure(text="Импорт каталога…")

        def work() -> None:
            try:
                products = import_catalog(Path(path))
                error: Exception | None = None
            except Exception as exc:  # noqa: BLE001
                products = []
                error = exc

            def done() -> None:
                self._csv_import_busy = False
                self.upload_csv_btn.configure(state="normal", text="Выбрать CSV / XLSX…")
                self.reload_cache_btn.configure(state="normal")
                self.build_feed_btn.configure(state="normal")
                if error is not None:
                    messagebox.showerror("Ошибка загрузки", str(error))
                    self.status.configure(text="Ошибка импорта каталога")
                    return
                self.products = products
                self.selected_index = None
                self._invalidate_incomplete_cache()
                self._set_upload_info(
                    f"Загружено: {Path(path).name}\n"
                    f"Товаров: {len(products)}\n"
                    f"Категорий Avito: {len(self.catalog)}\n\n"
                    f"Источник: {path}\n"
                    f"Маппинг: {MAPPING_PATH}\n"
                    f"Фид: {FEED_OUTPUT_PATH}"
                )
                self._refresh_list()
                self._update_status_cheap()
                self._start_gap_preload()
                messagebox.showinfo("Готово", f"Загружено товаров: {len(products)}")

            self.after(0, done)

        threading.Thread(target=work, daemon=True, name="catalog-import").start()

    def _build_feed(self) -> None:
        meta = load_products_meta()
        source = Path(meta.get("source_path") or "")
        if not source.exists():
            messagebox.showwarning(
                "Нет исходного файла",
                "Сначала загрузите CSV/XLSX (нужен путь к файлу для фида).",
            )
            return
        self.build_feed_btn.configure(state="disabled", text="Фид…")
        self.status.configure(text="Формирую Avito XML фид…")
        require_complete = self.feed_require_complete.get()

        def work() -> None:
            try:
                mapping_data = load_mapping()
                mappings = mapping_data.get("mappings") or {}
                ads, stats = convert_with_mapping(
                    source,
                    mappings,
                    config=config_from_env(),
                    require_complete=require_complete,
                )
                out = write_xml(ads, FEED_OUTPUT_PATH)
                error: Exception | None = None
            except Exception as exc:  # noqa: BLE001
                out = FEED_OUTPUT_PATH
                stats = {}
                error = exc

            def done() -> None:
                self.build_feed_btn.configure(state="normal", text="Сформировать фид")
                if error is not None:
                    messagebox.showerror("Ошибка фида", str(error))
                    self.status.configure(text="Ошибка формирования фида")
                    return
                self.status.configure(
                    text=f"Фид готов: {stats.get('written', 0)} объявлений → {out.name}"
                )
                self._set_upload_info(
                    f"Фид сформирован\n"
                    f"Файл: {out}\n\n"
                    f"Режим обязательных полей: {'только полные' if require_complete else 'включать неполные'}\n"
                    f"Строк в каталоге: {stats.get('rows', 0)}\n"
                    f"Записано в фид: {stats.get('written', 0)}\n"
                    f"Без категории: {stats.get('skipped_unmapped', 0)}\n"
                    f"Неполные поля: {stats.get('skipped_incomplete', 0)}\n"
                    f"Пропуск (политика/сток): {stats.get('skipped_policy', 0)}\n"
                    f"Ошибки строк: {stats.get('errors', 0)}"
                )
                messagebox.showinfo(
                    "Фид готов",
                    (
                        f"Режим: {'только полные' if require_complete else 'включать неполные'}\n"
                        f"Записано: {stats.get('written', 0)}\n"
                        f"Без категории: {stats.get('skipped_unmapped', 0)}\n"
                        f"Неполные: {stats.get('skipped_incomplete', 0)}\n\n"
                        f"{out}"
                    ),
                )

            self.after(0, done)

        threading.Thread(target=work, daemon=True, name="build-feed").start()

    def _reload_cache(self) -> None:
        self.products = load_products_cache()
        self.mapping = load_mapping()
        self._invalidate_incomplete_cache()
        self.selected_index = None
        self._refresh_list()
        self._update_status_cheap()
        self._start_gap_preload()
        meta = load_products_meta()
        self._set_upload_info(
            f"Кэш товаров: {len(self.products)}\n"
            f"Источник: {meta.get('source_path') or meta.get('source') or '—'}\n"
            f"Категорий Avito: {len(self.catalog)}\n"
            f"Маппинг: {MAPPING_PATH}"
        )

    def _set_upload_info(self, text: str) -> None:
        self.upload_info.configure(state="normal")
        self.upload_info.delete("1.0", "end")
        self.upload_info.insert("1.0", text)
        self.upload_info.configure(state="disabled")

    def _mapped_category(self, name: str) -> str:
        return get_category(name, self.mapping) or ""

    def _mapping_gap_for(self, name: str, product: dict | None = None) -> dict:
        cached = self._incomplete_cache.get(name)
        if cached is not None:
            return cached
        if not self._gaps_ready:
            return self._provisional_gap(name)
        if product is None:
            product = next(
                (p for p in self.products if (p.get("name") or "") == name),
                None,
            )
        entry = get_entry(name, self.mapping)
        if not entry:
            report = {
                "status": "unmapped",
                "missing_required": [],
                "missing_optional": [],
                "path": "",
                "slug": "",
            }
        else:
            report = analyze_mapping_gaps(
                path=entry.get("path") or "",
                slug=entry.get("slug") or "",
                fields=entry.get("fields") or {},
                product=product,
            )
        self._incomplete_cache[name] = report
        return report

    def _provisional_gap(self, name: str) -> dict:
        entry = get_entry(name, self.mapping)
        if not entry or not (entry.get("path") or "").strip():
            return {
                "status": "unmapped",
                "missing_required": [],
                "missing_optional": [],
                "path": "",
                "slug": "",
            }
        path = (entry.get("path") or "").strip()
        slug = (entry.get("slug") or "").strip()
        if not slug:
            return {
                "status": "no_slug",
                "missing_required": ["slug"],
                "missing_optional": [],
                "path": path,
                "slug": "",
            }
        return {
            "status": "pending",
            "missing_required": [],
            "missing_optional": [],
            "path": path,
            "slug": slug,
        }

    def _entry_missing_required(self, name: str) -> bool:
        report = self._mapping_gap_for(name)
        status = report.get("status")
        if status in {"missing_required", "no_slug"}:
            return True
        if not self._gaps_ready and status == "pending":
            entry = get_entry(name, self.mapping)
            fields = (entry or {}).get("fields") or {}
            return not bool(fields)
        return False

    def _start_gap_preload(self) -> None:
        self._gaps_ready = False
        self._gap_preload_gen += 1
        gen = self._gap_preload_gen
        products = list(self.products)
        mapping_snapshot = self.mapping
        self.status.configure(text=f"Товаров: {len(products)}  ·  Считаю статусы полей…")

        def work() -> None:
            cache: dict[str, dict] = {}
            for product in products:
                if gen != self._gap_preload_gen or self._closing:
                    return
                name = (product.get("name") or "").strip()
                if not name:
                    continue
                entry = get_entry(name, mapping_snapshot)
                if not entry:
                    cache[name] = {
                        "status": "unmapped",
                        "missing_required": [],
                        "missing_optional": [],
                        "path": "",
                        "slug": "",
                    }
                else:
                    cache[name] = analyze_mapping_gaps(
                        path=entry.get("path") or "",
                        slug=entry.get("slug") or "",
                        fields=entry.get("fields") or {},
                        product=product,
                    )

            def done() -> None:
                if gen != self._gap_preload_gen or self._closing:
                    return
                self._incomplete_cache = cache
                self._gaps_ready = True
                self._refresh_list()
                self._update_status()

            self.after(0, done)

        threading.Thread(target=work, daemon=True, name="gap-preload").start()

    def _invalidate_incomplete_cache(self, name: str | None = None) -> None:
        if name is None:
            self._incomplete_cache.clear()
            self._gaps_ready = False
        else:
            self._incomplete_cache.pop(name, None)

    def _format_gap_badge(self, report: dict, category: str) -> str:
        status = report.get("status") or "unmapped"
        req = report.get("missing_required") or []
        opt = report.get("missing_optional") or []

        def _join(tags: list[str], limit: int = 4) -> str:
            if len(tags) <= limit:
                return ", ".join(tags)
            return ", ".join(tags[:limit]) + f" +{len(tags) - limit}"

        if status in {"unmapped", "no_slug"}:
            return "нет категории" if status == "unmapped" else "нет slug"
        if status == "pending":
            return "проверяем…"
        if status == "missing_required":
            return f"обяз: {_join(req)}"
        if status == "missing_optional":
            return f"необяз: {_join(opt)}"
        return "ок"

    def _short_category(self, category: str) -> str:
        category = (category or "").strip()
        if not category:
            return ""
        if " / " in category:
            return "… / " + " / ".join(category.split(" / ")[-2:])
        return category

    def _on_suggest_filter_toggle(self) -> None:
        self._refresh_suggestions(self._current_product())
        self._refresh_category_results()

    def _category_picker_hidden(self, product: dict | None = None) -> bool:
        if not self.suggest_only_unmapped.get():
            return False
        product = product if product is not None else self._current_product()
        if not product:
            return False
        name = (product.get("name") or "").strip()
        # Hide suggestions only when category is actually saved in mapping.
        # Pure UI preview (selected_category) should not affect "без категории".
        return bool(self._mapped_category(name))

    def _schedule_refresh_list(self) -> None:
        if self._list_refresh_after is not None:
            try:
                self.after_cancel(self._list_refresh_after)
            except Exception:  # noqa: BLE001
                pass
        self._list_refresh_after = self.after(LIST_SEARCH_DEBOUNCE_MS, self._refresh_list)

    def _refresh_list(self) -> None:
        if self._closing:
            return
        self._list_refresh_after = None
        query = (self.search_var.get() or "").strip().casefold()
        only_unmapped = bool(self.only_unmapped.get())
        only_incomplete = bool(self.only_incomplete_fields.get())

        filtered: list[dict] = []
        for product in self.products:
            name = product.get("name") or ""
            category = self._mapped_category(name)
            if only_unmapped and category:
                continue
            if only_incomplete and not self._entry_missing_required(name):
                continue
            blob = " ".join(
                [
                    name,
                    product.get("article") or "",
                    product.get("tip") or "",
                    product.get("brand") or "",
                ]
            ).casefold()
            if query and query not in blob:
                continue
            filtered.append(product)

        self.filtered = filtered
        prev_name = None
        if self.selected_index is not None and 0 <= self.selected_index < len(self.filtered):
            prev_name = self.filtered[self.selected_index].get("name")

        self.product_tree.delete(*self.product_tree.get_children())
        gap_note = "" if self._gaps_ready else "  ·  статусы считаются…"
        self.list_count_label.configure(
            text=f"В списке: {len(filtered)} из {len(self.products)}{gap_note}"
        )

        select_iid = None
        for idx, product in enumerate(filtered):
            name = product.get("name") or ""
            category = self._mapped_category(name)
            report = self._mapping_gap_for(name, product)
            status = report.get("status") or "unmapped"
            iid = self.product_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    name,
                    self._format_gap_badge(report, category),
                ),
                tags=(status,),
            )
            if prev_name and name == prev_name:
                select_iid = iid

        if select_iid:
            self.product_tree.selection_set(select_iid)
            self.product_tree.see(select_iid)

    def _on_tree_select(self, _event=None) -> None:
        sel = self.product_tree.selection()
        if not sel:
            return
        try:
            idx = int(sel[0])
        except ValueError:
            return
        self._select_product(idx)

    def _set_selected_category(self, label: str, *, slug: str = "") -> None:
        self.selected_category = (label or "").strip()
        if slug:
            self.selected_slug = slug
        elif self.selected_category in self.catalog_by_label:
            self.selected_slug = self.catalog_by_label[self.selected_category].get("slug") or ""
        else:
            self.selected_slug = ""
        if self.selected_category:
            extra = f"\nslug: {self.selected_slug}" if self.selected_slug else ""
            self.selected_category_label.configure(
                text=f"Выбрано:\n{self.selected_category}{extra}",
                style="Surface.TLabel",
            )
        else:
            self.selected_category_label.configure(
                text="Не выбрана",
                style="Muted.TLabel",
            )

    def _filter_categories(self, query: str) -> list[dict]:
        tokens = [t for t in query.strip().casefold().split() if t]
        if not tokens:
            return []
        hits: list[dict] = []
        for item in self.catalog:
            blob = f"{item.get('label', '')} {item.get('name', '')} {item.get('slug', '')}".casefold()
            if all(token in blob for token in tokens):
                hits.append(item)
                if len(hits) >= CATEGORY_RESULT_LIMIT:
                    break
        return hits

    def _refresh_suggestions(self, product: dict | None) -> None:
        self.suggest_list.delete(0, "end")
        self._suggest_hits = []
        if not product:
            self.suggest_list.insert("end", "Выберите товар — появятся ближайшие категории.")
            return
        if self._category_picker_hidden(product):
            self.suggest_list.insert(
                "end",
                "Категория уже задана — подсказки скрыты (снимите «Только без категории»).",
            )
            return
        suggestions = suggest_categories(self.catalog, product, limit=SUGGEST_LIMIT)
        self._suggest_hits = suggestions
        if not suggestions:
            self.suggest_list.insert("end", "Подходящих категорий не найдено — поиск ниже.")
            return
        for item in suggestions:
            self.suggest_list.insert("end", f"★ {item['label']}  (score {item.get('score', '')})")

    def _on_suggest_select(self, _event=None) -> None:
        sel = self.suggest_list.curselection()
        if not sel or not self._suggest_hits:
            return
        idx = int(sel[0])
        if idx < 0 or idx >= len(self._suggest_hits):
            return
        item = self._suggest_hits[idx]
        self._pick_category(item.get("label") or "", slug=item.get("slug") or "")

    def _refresh_category_results(self) -> None:
        self.category_list.delete(0, "end")
        if self._category_picker_hidden():
            self._category_filter_hits = []
            self.category_hits_label.configure(
                text="Поиск скрыт — товар уже с категорией («Только без категории»)."
            )
            self.category_list.insert(
                "end",
                "Снимите «Только без категории», чтобы сменить категорию.",
            )
            return
        query = self.category_search_var.get() if hasattr(self, "category_search_var") else ""
        hits = self._filter_categories(query)
        self._category_filter_hits = hits
        q = query.strip()
        if not q:
            self.category_hits_label.configure(
                text=f"Всего листьев: {len(self.catalog)}. Введите слово для поиска."
            )
            return
        self.category_hits_label.configure(
            text=f"Найдено: {len(hits)}"
            + ("+" if len(hits) >= CATEGORY_RESULT_LIMIT else "")
        )
        for item in hits[:40]:
            self.category_list.insert("end", item["label"])

    def _on_category_select(self, _event=None) -> None:
        sel = self.category_list.curselection()
        if not sel or not self._category_filter_hits:
            return
        idx = int(sel[0])
        if idx < 0 or idx >= len(self._category_filter_hits):
            return
        item = self._category_filter_hits[idx]
        self._pick_category(item.get("label") or "", slug=item.get("slug") or "")

    def _clear_fields_ui(self, message: str = "") -> None:
        for child in self.fields_frame.winfo_children():
            child.destroy()
        self.field_vars = {}
        if message:
            self.fields_hint.configure(text=message)

    def _render_fields(
        self,
        product: dict,
        *,
        slug: str,
        path: str,
        saved_fields: dict[str, str] | None = None,
    ) -> None:
        for child in self.fields_frame.winfo_children():
            child.destroy()
        self.field_vars = {}
        if not slug:
            self.fields_hint.configure(text="Нет slug категории — поля недоступны.")
            return
        rows = autofill_fields(
            slug,
            product,
            path=path,
            include_universal=False,
            include_important_optional=True,
        )
        if saved_fields:
            for row in rows:
                tag = row["tag"]
                if tag in saved_fields and saved_fields[tag]:
                    row["value"] = saved_fields[tag]
                    row["source"] = "saved"
        if not rows:
            self.fields_hint.configure(
                text=f"Для slug «{slug}» taxonomy-полей нет."
            )
            return
        filled_n = sum(1 for r in rows if r.get("value"))
        required_n = sum(1 for r in rows if r.get("required_now"))
        self.fields_hint.configure(
            text=(
                f"Полей: {len(rows)} · обязательных сейчас: {required_n} · "
                f"автозаполнено: {filled_n} · avito_fields_{slug}.json"
            )
        )
        for i, row in enumerate(rows):
            tag = row["tag"]
            label = row.get("label") or tag
            source = row.get("source") or ""
            required_now = bool(row.get("required_now"))
            values = row.get("values") or []
            ttk.Label(
                self.fields_frame,
                text=(
                    f"{tag} — {label}"
                    + (" *" if required_now else "")
                    + (f" [{source}]" if source else "")
                ),
                style="Surface.TLabel",
            ).grid(row=i, column=0, sticky="w", pady=2)
            var = tk.StringVar(value=row.get("value") or "")
            self.field_vars[tag] = var
            if values and len(values) <= 40 and not row.get("is_catalog"):
                ttk.Combobox(
                    self.fields_frame, textvariable=var, values=values, width=48
                ).grid(row=i, column=1, sticky="ew", padx=(8, 0), pady=2)
            else:
                ttk.Entry(self.fields_frame, textvariable=var, width=50).grid(
                    row=i, column=1, sticky="ew", padx=(8, 0), pady=2
                )

    def _pick_category(self, label: str, *, slug: str = "") -> None:
        self._set_selected_category(label, slug=slug)
        product = self._current_product()
        if product:
            tip = (product.get("tip") or "").strip()
            if not self.category_search_var.get().strip() and tip:
                self.category_search_var.set(tip[:40])
            self._refresh_suggestions(product)
            self._render_fields(
                product,
                slug=self.selected_slug,
                path=self.selected_category,
            )
            # Selection is only a preview: user must click "Сохранить".
            if "превью" not in self.fields_hint.cget("text"):
                self.fields_hint.configure(
                    text=self.fields_hint.cget("text") + "  ·  превью (не сохранено)"
                )
        self._refresh_category_results()

    def _collect_field_values(self) -> dict[str, str]:
        return {
            tag: var.get().strip()
            for tag, var in self.field_vars.items()
            if var.get().strip()
        }

    def _save_all_complete(self) -> None:
        if not self.products:
            messagebox.showwarning("Нет товаров", "Сначала загрузите каталог.")
            return
        if getattr(self, "_save_all_busy", False):
            return
        self._save_all_busy = True
        self.status.configure(text="Сохраняю категории... (может занять время)")

        def work() -> None:
            error: Exception | None = None
            try:
                stats = save_all_from_suggestions(
                    self.products,
                    self.catalog,
                    skip_existing=True,
                )
            except Exception as exc:  # noqa: BLE001
                error = exc
                stats = {"saved": 0, "skipped": 0, "incomplete": 0}

            def done() -> None:
                self._save_all_busy = False
                if error is not None:
                    messagebox.showerror("Ошибка сохранения", str(error))
                    self.status.configure(text="Ошибка сохранения")
                    return

                self.mapping = load_mapping()
                self._invalidate_incomplete_cache()
                self._refresh_list()
                self._update_status_cheap()
                self._start_gap_preload()
                messagebox.showinfo(
                    "Сохранение категорий",
                    (
                        f"Сохранено: {stats['saved']}\n"
                        f"Уже были / пропущены: {stats['skipped']}\n"
                        f"Без уверенной подсказки: {stats['incomplete']}"
                    ),
                )
                self.status.configure(text="Сохранение завершено")

            self.after(0, done)

        threading.Thread(target=work, daemon=True, name="save-all-from-suggestions").start()

    def _select_product(self, index: int) -> None:
        if index < 0 or index >= len(self.filtered):
            return
        self.selected_index = index
        product = self.filtered[index]
        name = product.get("name") or ""
        entry = get_entry(name, self.mapping)
        category = (entry or {}).get("path") or ""
        slug = (entry or {}).get("slug") or ""
        saved_fields = (entry or {}).get("fields") or {}

        self.detail_title.configure(text=name)
        report = self._mapping_gap_for(name, product)
        gap_line = self._format_gap_badge(report, category)
        saved_brand = ""
        if isinstance(saved_fields, dict):
            saved_brand = (
                saved_fields.get("Brand")
                or saved_fields.get("Producer")
                or saved_fields.get("Manufacturer")
                or ""
            )
        self.detail_meta.configure(
            text=(
                f"Артикул: {product.get('article') or '—'}\n"
                f"Тип: {product.get('tip') or '—'}\n"
                f"Бренд: {product.get('brand') or saved_brand or '—'}\n"
                f"Цена: {product.get('price') or '—'}  ·  Остаток: {product.get('stock') or '—'}\n"
                f"Статус полей: {gap_line}"
            )
        )

        self._set_selected_category(category, slug=slug)
        self._refresh_suggestions(product)

        if self._category_picker_hidden(product):
            self.category_search_var.set("")
            self._refresh_category_results()
        elif category:
            self.category_search_var.set(category.rsplit(" / ", 1)[-1])
            self._refresh_category_results()
        else:
            suggestions = suggest_categories(self.catalog, product, limit=1)
            if suggestions:
                self.category_search_var.set(suggestions[0].get("name") or "")
            else:
                tip = (product.get("tip") or "").strip()
                self.category_search_var.set(tip[:40] if tip else "")
            self._refresh_category_results()

        if self.selected_slug:
            self._render_fields(
                product,
                slug=self.selected_slug,
                path=self.selected_category,
                saved_fields=saved_fields if isinstance(saved_fields, dict) else None,
            )
        else:
            suggestions = suggest_categories(self.catalog, product, limit=1)
            if suggestions:
                preview = suggestions[0]
                self._render_fields(
                    product,
                    slug=preview.get("slug") or "",
                    path=preview.get("label") or "",
                )
                self.fields_hint.configure(
                    text=self.fields_hint.cget("text") + "  ·  превью (не сохранено)"
                )
            else:
                self._clear_fields_ui("Нет категории — выберите подсказку или найдите вручную.")

        item = self.catalog_by_label.get(category) if category else None
        show_slug = slug or ((item or {}).get("slug") if item else "—")
        self.detail_extra.configure(state="normal")
        self.detail_extra.delete("1.0", "end")
        self.detail_extra.insert(
            "1.0",
            f"WB: {product.get('wb') or '—'}\n"
            f"OZON: {product.get('ozon') or '—'}\n"
            f"OEM: {product.get('oem') or '—'}\n"
            f"Slug: {show_slug}\n"
            f"Маппинг: {MAPPING_PATH}",
        )
        self.detail_extra.configure(state="disabled")

    def _current_product(self) -> dict | None:
        if self.selected_index is None:
            return None
        if self.selected_index < 0 or self.selected_index >= len(self.filtered):
            return None
        return self.filtered[self.selected_index]

    def _save_category(self) -> None:
        product = self._current_product()
        if not product:
            messagebox.showwarning("Нет товара", "Сначала выберите товар слева.")
            return
        name = (product.get("name") or "").strip()
        category = (self.selected_category or "").strip()
        if not category:
            messagebox.showwarning("Пустая категория", "Выберите категорию из подсказок или поиска.")
            return
        fields = self._collect_field_values()
        missing = []
        if self.selected_slug:
            rows = autofill_fields(
                self.selected_slug, product, path=category, include_universal=False
            )
            for row in rows:
                tag = row["tag"]
                value = fields.get(tag) or row.get("value") or ""
                if not str(value).strip():
                    missing.append(tag)
                else:
                    fields[tag] = str(value).strip()
        if missing:
            preview = ", ".join(missing[:8])
            if len(missing) > 8:
                preview += ", ..."
            messagebox.showwarning(
                "Сохранено с пропусками",
                "Не заполнены обязательные поля:\n" + preview,
            )
        try:
            self.mapping = set_category(
                name,
                category,
                slug=self.selected_slug,
                fields=fields,
            )
            self._invalidate_incomplete_cache(name)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Ошибка сохранения", str(exc))
            return

        # Do not run heavy batch-saves here: keep single "Сохранить" fast.
        self.mapping = load_mapping()
        self._invalidate_incomplete_cache()
        self._refresh_list()
        for idx, item in enumerate(self.filtered):
            if item.get("name") == name:
                self._select_product(idx)
                break
        self._update_status_cheap()
        self._start_gap_preload()
        messagebox.showinfo("Сохранено", "Текущий товар сохранён.")

    def _clear_category(self) -> None:
        product = self._current_product()
        if not product:
            return
        name = (product.get("name") or "").strip()
        self.mapping = set_category(name, "")
        self._invalidate_incomplete_cache(name)
        self._set_selected_category("")
        self.category_search_var.set("")
        self._refresh_category_results()
        self._refresh_suggestions(product)
        self._clear_fields_ui("Категория очищена.")
        self._refresh_list()
        self._update_status()

    def _update_status_cheap(self) -> None:
        mapped = sum(1 for p in self.products if self._mapped_category(p.get("name") or ""))
        total = len(self.products)
        self.status.configure(
            text=(
                f"Товаров: {total}  ·  С категорией: {mapped}  ·  "
                f"Без категории: {total - mapped}  ·  Считаю детальные статусы…"
            )
        )

    def _update_status(self) -> None:
        if not self._gaps_ready:
            self._update_status_cheap()
            return
        mapped = 0
        incomplete_req = 0
        incomplete_opt = 0
        unmapped = 0
        for p in self.products:
            name = p.get("name") or ""
            report = self._incomplete_cache.get(name) or self._provisional_gap(name)
            status = report.get("status")
            if status in {"unmapped", "no_slug"}:
                unmapped += 1
            elif status == "missing_required":
                mapped += 1
                incomplete_req += 1
            elif status == "missing_optional":
                mapped += 1
                incomplete_opt += 1
            else:
                mapped += 1
        total = len(self.products)
        self.status.configure(
            text=(
                f"Товаров: {total}  ·  "
                f"Красный/без кат.: {unmapped}  ·  "
                f"Оранж/обяз.: {incomplete_req}  ·  "
                f"Жёлт/необяз.: {incomplete_opt}  ·  "
                f"Категорий: {len(self.catalog)}  ·  {MAPPING_PATH.name}"
            )
        )


def main() -> None:
    from app.paths import ensure_work_dirs

    ensure_work_dirs()
    app = MappingApp()
    app.mainloop()


if __name__ == "__main__":
    main()
