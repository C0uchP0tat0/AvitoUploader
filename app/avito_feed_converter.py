"""Convert InSales CSV export to Avito Autoload XML feed.

Important: in Avito XML, <Category> is the TOP-level catalog value
(e.g. "Охота и рыбалка"), NOT the leaf name. Leaf placement is done via
GoodsType / EquipmentType / TourismType / GoodsSubType / SparePartType etc.
Schemas come from GET /autoload/v1/user-docs/node/{slug}/fields.
"""
from __future__ import annotations

import csv
import html
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence
from xml.etree.ElementTree import Element, SubElement, ElementTree, tostring

from bs4 import BeautifulSoup

from app.paths import RESOURCE_ROOT


@dataclass(frozen=True, slots=True)
class CategoryProfile:
    """Official Avito leaf profile: Category + required taxonomy tags."""

    slug: str
    # Exact values from user-docs fields API (preserve \xa0 where Avito uses it).
    tags: dict[str, str]


def _p(slug: str, **tags: str) -> CategoryProfile:
    return CategoryProfile(slug=slug, tags=tags)


# --- Official leaf profiles (from /autoload/v1/user-docs/node/{slug}/fields) ---

PROFILE_SIGHT_ACCESSORIES = _p(
    "aksessuary_dlya_pricelov",
    Category="Охота и рыбалка",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    EquipmentType="Охота",
    EquipmentSubType="Аксессуары для прицелов",
)
PROFILE_SIGHTS = _p(
    "pricely_i",
    Category="Охота и рыбалка",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    EquipmentType="Охота",
    EquipmentSubType="Прицелы",
    SightType="Оптический",
)
PROFILE_HUNTING_LIGHTS = _p(
    "fonari_i_lampy",
    Category="Охота и рыбалка",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    EquipmentType="Охота",
    EquipmentSubType="Фонари и лампы",
)
PROFILE_SAFES = _p(
    "seify_i_shkafy",
    Category="Охота и рыбалка",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    EquipmentType="Охота",
    EquipmentSubType="Хранение оружия и\xa0аксессуары",
    GoodsSubType="Сейфы и\xa0шкафы",
)
PROFILE_MULTITOOLS = _p(
    "multituly",
    Category="Охота и рыбалка",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    EquipmentType="Ножи, мультитулы, топоры",
    EquipmentSubType="Мультитулы",
)
PROFILE_FISHING = _p(
    "rybolovnoe_snaryazhenie",
    Category="Охота и рыбалка",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    EquipmentType="Рыбалка",
    EquipmentSubType="Эхолоты и\xa0снаряжение",
    GoodsSubType="Рыболовное снаряжение",
)
PROFILE_ECHO = _p(
    "ekholoty",
    Category="Охота и рыбалка",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    EquipmentType="Рыбалка",
    EquipmentSubType="Эхолоты и\xa0снаряжение",
    GoodsSubType="Эхолоты",
)

PROFILE_MICROSCOPES = _p(
    "mikroskopy",
    Category="Оборудование для бизнеса",
    Condition="Новое",
    GoodsType="Лабораторное",
    GoodsSubType="Микроскопы",
    Availability="В наличии",
)

PROFILE_TOURISM_LIGHTS = _p(
    "fonari_i_lampy_turizm",
    Category="Спорт и отдых",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Туризм и\xa0отдых на\xa0природе",
    TourismType="Фонари и\xa0лампы",
)
PROFILE_TOURISM_CASES = _p(
    "chekhly",
    Category="Спорт и отдых",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Туризм и\xa0отдых на\xa0природе",
    TourismType="Туристическое снаряжение",
    GoodsSubType="Чехлы",
)
PROFILE_SLEEPING_BAGS = _p(
    "spalnye_meshki",
    Category="Спорт и отдых",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Туризм и\xa0отдых на\xa0природе",
    TourismType="Спальные мешки",
)
PROFILE_TENTS = _p(
    "palatki",
    Category="Спорт и отдых",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Туризм и\xa0отдых на\xa0природе",
    TourismType="Палатки, тенты, шатры",
    GoodsSubType="Палатки",
)
PROFILE_AWNINGS = _p(
    "tenty",
    Category="Спорт и отдых",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Туризм и\xa0отдых на\xa0природе",
    TourismType="Палатки, тенты, шатры",
    GoodsSubType="Тенты",
)
PROFILE_BACKPACKS = _p(
    "ryukzaki_turisticheskie",
    Category="Спорт и отдых",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Туризм и\xa0отдых на\xa0природе",
    TourismType="Рюкзаки и\xa0экипировка",
    GoodsSubType="Рюкзаки туристические",
)
PROFILE_NAVIGATORS = _p(
    "navigatory",
    Category="Спорт и отдых",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Туризм и\xa0отдых на\xa0природе",
    TourismType="Туристическое снаряжение",
    GoodsSubType="Навигаторы",
)

PROFILE_BINOCULARS_TELESCOPES = _p(
    "binokli_i_teleskopy",
    Category="Фототехника",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Бинокли и телескопы",
)
PROFILE_STUDIO_LIGHTS = _p(
    "studiinye_lampy_i_osvetiteli_2304301",
    Category="Фототехника",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Оборудование и аксессуары",
    GoodsSubType="Студийное оборудование",
    ProductType="Студийные лампы и осветители",
)
PROFILE_TRIPODS = _p(
    "shtativy_2304299",
    Category="Фототехника",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Оборудование и аксессуары",
    GoodsSubType="Студийное оборудование",
    ProductType="Штативы",
)

PROFILE_MOSAICS = _p(
    "mozaiki_vyshivki_gobeleny",
    Category="Коллекционирование",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Картины",
    GoodsSubType="Мозаики, вышивки, гобелены",
)
PROFILE_RC_MODELS = _p(
    "radioupravlyaemye_modeli",
    Category="Коллекционирование",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Модели, фигурки, куклы",
    GoodsSubType="Модели",
    ProductType="Радиоуправляемые модели",
)
PROFILE_LIGHTERS = _p(
    "pepelnicy_zazhigalki",
    Category="Коллекционирование",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Пепельницы, зажигалки",
)

PROFILE_MICROPHONES = _p(
    "mikrofony__radiosistemy_i_aksessuary_",
    Category="Аудио и видео",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Микрофоны, радиосистемы и аксессуары",
)
PROFILE_ROUTERS = _p(
    "modemy_i_routery_3733",
    Category="Телефоны",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Аксессуары",
    GoodsSubType="Модемы и роутеры",
)
PROFILE_NETWORK = _p(
    "setevoe_oborudovanie",
    Category="Товары для компьютера",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Сетевое оборудование",
    Delivery="Выключена",
)
PROFILE_UPS = _p(
    "ibp_setevye_filtry",
    Category="Оргтехника и расходники",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="ИБП, сетевые фильтры",
)
PROFILE_CARTRIDGES = _p(
    "kartridzhi_dlya_lazernykh_printerov",
    Category="Оргтехника и расходники",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Картриджи",
    ProductsSubType="Картриджи для лазерных принтеров",
)

PROFILE_DRILLS = _p(
    "dreli_i_shurupovyorty",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Инструменты",
    ToolType="Электроинструменты",
    ToolSubType="Дрели и шуруповёрты",
)
PROFILE_SWITCHES = _p(
    "drugoe_elektrika",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Стройматериалы",
    GoodsSubType="Электрика",
    ElectricsType="Другое",
)
PROFILE_UZO = _p(
    "uzo_i_drugie_ustroistva_zashity",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Стройматериалы",
    GoodsSubType="Электрика",
    ElectricsType="Устройства защиты, контроля и управления",
)
PROFILE_PANEL_GEAR = _p(
    "shitovoe_i_elektromontazhnoe_oborudovanie",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Стройматериалы",
    GoodsSubType="Электрика",
    ElectricsType="Щитовое и электромонтажное оборудование",
)
PROFILE_BUILDING_LIGHTS = _p(
    "osveshenie_electrics",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Стройматериалы",
    GoodsSubType="Электрика",
    ElectricsType="Освещение",
)
PROFILE_SCREWS = _p(
    "samorezy",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Стройматериалы",
    GoodsSubType="Крепёж",
    FastenersType="Саморезы",
    ScrewType="Универсальные",
    TipType="Острый",
    PackagingType="Упаковка",
    PriceFor="Упаковку",
    QuantityPerPackage="100",
    PackageWeight="0.5",
    MinSalePackage="1",
    Diameter="3.5",
    Length="16",
)
PROFILE_FASTENERS = _p(
    "krepezh_drugoe",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Стройматериалы",
    GoodsSubType="Крепёж",
    FastenersType="Другое",
)
PROFILE_CABLES = _p(
    "kabeli_i_provoda",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Стройматериалы",
    GoodsSubType="Электрика",
    ElectricsType="Кабели и провода",
    DeviceType="Витая пара",
    CoresNumber="4",
    PackagingType="Упаковка",
    PackageQuantity="1",
    CoreSection="0.5",
)

# Auto spare parts
_AUTO = dict(
    Category="Запчасти и аксессуары",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Запчасти",
    ProductType="Для автомобилей",
    Availability="В наличии",
)
PROFILE_BRAKES = _p("tormoznaia_sistema_5539", **_AUTO, SparePartType="Тормозная система")
PROFILE_SUSPENSION = _p("podveska", **_AUTO, SparePartType="Подвеска")
PROFILE_COOLING = _p("sistema_oxlazdeniia", **_AUTO, SparePartType="Система охлаждения")
PROFILE_TRANSMISSION = _p(
    "transmissiia_i_privod",
    **_AUTO,
    SparePartType="Трансмиссия и привод",
    TransmissionSparePartType="Сцепление",
)
PROFILE_ENGINE = _p(
    "dvigatel",
    **_AUTO,
    SparePartType="Двигатель",
    EngineSparePartType="Блок цилиндров, головка, картер",
)
PROFILE_FUEL = _p(
    "toplivnaia_i_vyxlopnaia_sistemy",
    **_AUTO,
    SparePartType="Топливная и выхлопная системы",
)
PROFILE_ELECTRICS = _p("elektrooborudovanie", **_AUTO, SparePartType="Электрооборудование")
PROFILE_STEERING = _p("rulevoe_upravlenie", **_AUTO, SparePartType="Рулевое управление")
PROFILE_CABIN = _p("salon", **_AUTO, SparePartType="Салон")
PROFILE_OEM_LIGHTS = _p("avtosvet", **_AUTO, SparePartType="Автосвет")
PROFILE_BATTERIES = _p("akkumuliatory_5530", **_AUTO, SparePartType="Аккумуляторы")
PROFILE_EXTRA_LIGHT = _p(
    "dopolnitelnyi_svet",
    Category="Запчасти и аксессуары",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Аксессуары",
    ProductType="Защита и декор",
    AccessoryType="Дополнительный свет",
)
PROFILE_WINCH_PLATE = _p(
    "silovye_bampery_i_porogi",
    Category="Запчасти и аксессуары",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Аксессуары",
    ProductType="Защита и декор",
    AccessoryType="Силовые бамперы и пороги",
    ProtectionType="Площадка под лебедку",
)
PROFILE_SNORKEL = _p(
    "shnorkeli",
    Category="Запчасти и аксессуары",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Аксессуары",
    ProductType="Защита и декор",
    AccessoryType="Шноркели",
)
PROFILE_ENGINE_PROTECTION = _p(
    "dlya_kartera_i_kpp",
    Category="Запчасти и аксессуары",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Аксессуары",
    ProductType="Защита и декор",
    AccessoryType="Для картера и КПП",
    ProtectionType="Картера двигателя",
    Brand="РИФ",
)
PROFILE_WINCH_GEAR = _p(
    "trosy__stropy_i_lebyodki_stropy",
    Category="Запчасти и аксессуары",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Аксессуары",
    ProductType="Набор автомобилиста",
    AccessorySubType="Тросы, стропы и лебёдки",
)
PROFILE_CANISTERS = _p(
    "kanistry_i_voronki",
    Category="Запчасти и аксессуары",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Аксессуары",
    ProductType="Набор автомобилиста",
    AccessorySubType="Канистры и воронки",
)
PROFILE_CAPS = _p(
    "kolpaki",
    Category="Запчасти и аксессуары",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Шины, диски и колёса",
    ProductType="Колпаки",
    RimDiameter="13",
)
PROFILE_RIMS = _p(
    "diski",
    Category="Запчасти и аксессуары",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Шины, диски и колёса",
    ProductType="Диски",
    RimType="Штампованные",
    RimBolts="5",
    RimDiameter="16",
    RimBoltsDiameter="114.3",
    RimDIA="66.1",
    RimOffset="35",
    RimWidth="6.5",
)
PROFILE_BODY = _p(
    "kuzov",
    **_AUTO,
    SparePartType="Кузов",
    BodySparePartType="Защита",
)
PROFILE_GPS = _p(
    "gps_navigatory",
    Category="Запчасти и аксессуары",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="GPS-навигаторы",
)
PROFILE_PC_CASES = _p(
    "korpusa_",
    Category="Товары для компьютера",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Комплектующие",
    ProductsType="Корпуса",
)
PROFILE_PSU = _p(
    "bloki_pitaniya",
    Category="Товары для компьютера",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Комплектующие",
    ProductsType="Блоки питания",
)
PROFILE_HDD = _p(
    "zhyostkie_diski",
    Category="Товары для компьютера",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Комплектующие",
    ProductsType="Жёсткие диски",
)
PROFILE_FLASH = _p(
    "fleshki_i_karty_pamyati",
    Category="Товары для компьютера",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Флэшки и карты памяти",
)
PROFILE_MOTHERBOARDS = _p(
    "materinskie_platy",
    Category="Товары для компьютера",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Комплектующие",
    ProductsType="Материнские платы",
)
PROFILE_BITES = _p(
    "bury_dolota_piki",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Инструменты",
    ToolType="Расходные материалы и оснастка",
    ToolSubType="Буры, долота, пики",
)
PROFILE_SAW_BLADES = _p(
    "otreznye_krugi_i_pilnye_diski",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Инструменты",
    ToolType="Расходные материалы и оснастка",
    ToolSubType="Отрезные круги и пильные диски",
)
PROFILE_SCREWDRIVERS = _p(
    "otvyortki",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Инструменты",
    ToolType="Ручные инструменты",
    ToolSubType="Столярно-слесарные инструменты",
    CarpenterSubType="Отвёртки",
)
PROFILE_METAL_DETECTORS = _p(
    "metalloiskateli",
    Category="Спорт и отдых",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Туризм и\xa0отдых на\xa0природе",
    TourismType="Металлоискатели",
)
PROFILE_HARD_CASES = _p(
    "chekhly_i_keisy",
    Category="Охота и рыбалка",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    EquipmentType="Охота",
    EquipmentSubType="Хранение оружия и\xa0аксессуары",
    GoodsSubType="Чехлы и\xa0кейсы",
)
PROFILE_MICROWAVE = _p(
    "mikrovolnovye_pechi_i_zapchasti_peci",
    Category="Бытовая техника",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Для кухни",
    ProductType="Микроволновые печи и запчасти",
)
PROFILE_HEATERS = _p(
    "obgorevateli",
    Category="Бытовая техника",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Климатическое оборудование",
    ProductType="Обогреватели",
)
PROFILE_TOOL_BAGS = _p(
    "yashiki_telezhki_i_sumki_dlya_instrumentov",
    Category="Запчасти и аксессуары",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Инструменты",
    GoodsSubType="Ящики, тележки и сумки для инструментов",
)
PROFILE_SOLDERING = _p(
    "payalniki_i_aksessuary_dlya_paiki",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Инструменты",
    ToolType="Газовое и сварочное оборудование",
    ToolSubType="Паяльники и аксессуары для пайки",
    SolderingSubType="Паяльники и паяльные станции",
)
PROFILE_CLAMPS = _p(
    "tiski_i_strubciny",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Инструменты",
    ToolType="Ручные инструменты",
    ToolSubType="Столярно-слесарные инструменты",
    CarpenterSubType="Тиски и струбцины",
    DeviceType="Струбцины",
    ClampType="F-образная",
    Brand="KRAFTOOL",
)
PROFILE_ABRASIVES = _p(
    "shlifovalnye_krugi_i_nasadki",
    Category="Ремонт и строительство",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Инструменты",
    ToolType="Расходные материалы и оснастка",
    ToolSubType="Шлифовальные круги и насадки",
)
PROFILE_PC_COOLING = _p(
    "sistemy_okhlazhdeniya",
    Category="Товары для компьютера",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Комплектующие",
    ProductsType="Системы охлаждения",
    ProductSubType="Кулеры для процессоров",
)
PROFILE_FLASHES = _p(
    "fotovspyshki_2304297",
    Category="Фототехника",
    AdType="Товар приобретен на продажу",
    Condition="Новое",
    GoodsType="Оборудование и аксессуары",
    GoodsSubType="Студийное оборудование",
    ProductType="Фотовспышки",
)

# Keyword (in tip/title/WB/OZON) → official profile. Order matters (first match wins).
DEFAULT_PROFILE_RULES: tuple[tuple[str, CategoryProfile], ...] = (
    # Skip / sensitive — handled separately via skip rules if needed.
    ("микропрепарат", PROFILE_MICROSCOPES),
    ("набор для опытов", PROFILE_MICROSCOPES),
    ("микроскоп", PROFILE_MICROSCOPES),
    # Optics / hunting
    ("кронштейн", PROFILE_SIGHT_ACCESSORIES),
    ("кольца для прицела", PROFILE_SIGHT_ACCESSORIES),
    ("кольца vector", PROFILE_SIGHT_ACCESSORIES),
    ("кольца veber", PROFILE_SIGHT_ACCESSORIES),
    ("аксессуары для оружия", PROFILE_SIGHT_ACCESSORIES),
    ("ик-осветитель", PROFILE_SIGHT_ACCESSORIES),
    ("крепление на оружие", PROFILE_SIGHT_ACCESSORIES),
    ("мушка и целик", PROFILE_SIGHT_ACCESSORIES),
    ("прицел", PROFILE_SIGHTS),
    ("сейф", PROFILE_SAFES),
    ("эхолот", PROFILE_ECHO),
    ("леска", PROFILE_FISHING),
    ("мультитул", PROFILE_MULTITOOLS),
    # Photo / optics
    ("планетари", PROFILE_BINOCULARS_TELESCOPES),
    ("телескоп", PROFILE_BINOCULARS_TELESCOPES),
    ("бинокл", PROFILE_BINOCULARS_TELESCOPES),
    ("софтбокс", PROFILE_STUDIO_LIGHTS),
    ("осветитель", PROFILE_STUDIO_LIGHTS),
    ("студийный", PROFILE_STUDIO_LIGHTS),
    ("импульсн", PROFILE_STUDIO_LIGHTS),
    ("отражатель", PROFILE_STUDIO_LIGHTS),
    ("зонт-отражатель", PROFILE_STUDIO_LIGHTS),
    ("микрофон", PROFILE_MICROPHONES),
    ("радиосистем", PROFILE_MICROPHONES),
    ("штатив", PROFILE_TRIPODS),
    # Tourism
    ("налобн", PROFILE_TOURISM_LIGHTS),
    ("фонар", PROFILE_TOURISM_LIGHTS),
    ("спальник", PROFILE_SLEEPING_BAGS),
    ("палатк", PROFILE_TENTS),
    ("маркиз", PROFILE_AWNINGS),
    ("тент", PROFILE_AWNINGS),
    ("рюкзак", PROFILE_BACKPACKS),
    ("чехол", PROFILE_TOURISM_CASES),
    ("навигатор", PROFILE_NAVIGATORS),
    ("gps", PROFILE_GPS),
    # Collectibles / RC
    ("мозаик", PROFILE_MOSAICS),
    ("картина", PROFILE_MOSAICS),
    ("пазл", PROFILE_MOSAICS),
    ("радиоуправляем", PROFILE_RC_MODELS),
    ("р/у", PROFILE_RC_MODELS),
    ("remo hobby", PROFILE_RC_MODELS),
    ("himoto", PROFILE_RC_MODELS),
    ("wpl", PROFILE_RC_MODELS),
    ("cada", PROFILE_RC_MODELS),
    ("запчасти для танков", PROFILE_RC_MODELS),
    ("шестерн", PROFILE_RC_MODELS),
    ("подножк", PROFILE_RC_MODELS),
    ("зажигалка", PROFILE_LIGHTERS),
    ("zippo", PROFILE_LIGHTERS),
    ("пепельниц", PROFILE_LIGHTERS),
    # PC / electronics
    ("материнская плата", PROFILE_MOTHERBOARDS),
    ("socket am", PROFILE_MOTHERBOARDS),
    ("soc-1700", PROFILE_MOTHERBOARDS),
    ("корпус для компьютера", PROFILE_PC_CASES),
    ("minitower", PROFILE_PC_CASES),
    ("mid tower", PROFILE_PC_CASES),
    ("1stplayer", PROFILE_PC_CASES),
    ("raijintek", PROFILE_PC_CASES),
    ("ginzzu cl", PROFILE_PC_CASES),
    ("ginzzu v320", PROFILE_PC_CASES),
    ("блок питания", PROFILE_PSU),
    ("ssd диск", PROFILE_HDD),
    ("ssd-", PROFILE_HDD),
    ("карта памяти", PROFILE_FLASH),
    ("micro securedigital", PROFILE_FLASH),
    # Office / electronics
    ("картридж", PROFILE_CARTRIDGES),
    ("ибп", PROFILE_UPS),
    ("сетевой фильтр", PROFILE_UPS),
    ("сетевой стабилизатор", PROFILE_UPS),
    ("аккумуляторная батарея для ибп", PROFILE_UPS),
    ("маршрутизатор", PROFILE_ROUTERS),
    ("роутер", PROFILE_ROUTERS),
    ("витая пара", PROFILE_CABLES),
    ("кабель витая", PROFILE_CABLES),
    ("сетевое оборудование", PROFILE_NETWORK),
    ("коммутатор", PROFILE_NETWORK),
    ("микроволнов", PROFILE_MICROWAVE),
    ("тепловая пуш", PROFILE_HEATERS),
    ("тепловые пуш", PROFILE_HEATERS),
    ("тепловентилятор", PROFILE_HEATERS),
    ("нагреватель/тепловентилятор", PROFILE_HEATERS),
    ("завеса тепловая", PROFILE_HEATERS),
    ("терморегулятор", PROFILE_HEATERS),
    ("обогреватель", PROFILE_HEATERS),
    ("пушка тепловая", PROFILE_HEATERS),
    ("ballu", PROFILE_HEATERS),
    ("клапан термостатический", PROFILE_HEATERS),
    ("датчик температуры", PROFILE_HEATERS),
    ("для отопительных", PROFILE_HEATERS),
    ("металлоискател", PROFILE_METAL_DETECTORS),
    ("катушка mars", PROFILE_METAL_DETECTORS),
    ("катушка minelab", PROFILE_METAL_DETECTORS),
    ("защитный ударопрочный", PROFILE_HARD_CASES),
    ("защитные кейсы", PROFILE_HARD_CASES),
    ("кейс защитный", PROFILE_HARD_CASES),
    # Tools / construction
    ("дрель", PROFILE_DRILLS),
    ("шуруповерт", PROFILE_DRILLS),
    ("шуруповёрт", PROFILE_DRILLS),
    ("бур,", PROFILE_BITES),
    ("буры", PROFILE_BITES),
    ("sds-plus", PROFILE_BITES),
    ("sds-max", PROFILE_BITES),
    ("зубило", PROFILE_BITES),
    ("пики-", PROFILE_BITES),
    ("пильные диск", PROFILE_SAW_BLADES),
    ("полотна для электролобзиков", PROFILE_SAW_BLADES),
    ("набор отверток", PROFILE_SCREWDRIVERS),
    ("отвёртк", PROFILE_SCREWDRIVERS),
    ("отвертк", PROFILE_SCREWDRIVERS),
    ("бокорез", PROFILE_SCREWDRIVERS),
    ("клещи", PROFILE_SCREWDRIVERS),
    ("ножницы по металлу", PROFILE_SCREWDRIVERS),
    ("паяльник", PROFILE_SOLDERING),
    ("струбцин", PROFILE_CLAMPS),
    ("верстаки, тиски", PROFILE_CLAMPS),
    ("шлифовальн", PROFILE_ABRASIVES),
    ("шлифмашина", PROFILE_ABRASIVES),
    ("пневмошлиф", PROFILE_ABRASIVES),
    ("сумки и пояса для инструмента", PROFILE_TOOL_BAGS),
    ("сумка для инструмента", PROFILE_TOOL_BAGS),
    ("сумка для переноски", PROFILE_TOOL_BAGS),
    ("ящик для инструмента", PROFILE_TOOL_BAGS),
    ("саморез", PROFILE_SCREWS),
    ("шуруп", PROFILE_SCREWS),
    ("метрический крепеж", PROFILE_FASTENERS),
    ("такелажный крепеж", PROFILE_FASTENERS),
    ("din 912", PROFILE_FASTENERS),
    ("din 965", PROFILE_FASTENERS),
    ("din 6334", PROFILE_FASTENERS),
    ("din 1480", PROFILE_FASTENERS),
    ("хомут", PROFILE_FASTENERS),
    ("узо", PROFILE_UZO),
    ("устройство защитного отключения", PROFILE_UZO),
    ("дифференциальн", PROFILE_UZO),
    ("выключатель/переключатель модульный", PROFILE_UZO),
    ("щиток распределительный", PROFILE_PANEL_GEAR),
    ("щитовое", PROFILE_PANEL_GEAR),
    ("din-рейк", PROFILE_PANEL_GEAR),
    ("кабельный органайзер", PROFILE_PANEL_GEAR),
    ("полка перфорированная", PROFILE_PANEL_GEAR),
    ("выключатель", PROFILE_SWITCHES),
    ("контактор", PROFILE_SWITCHES),
    ("диммер", PROFILE_SWITCHES),
    ("розетка", PROFILE_SWITCHES),
    ("счетчик", PROFILE_SWITCHES),
    ("трансформатор тока", PROFILE_SWITCHES),
    ("реле контроля", PROFILE_SWITCHES),
    ("светильник", PROFILE_BUILDING_LIGHTS),
    ("прожектор", PROFILE_BUILDING_LIGHTS),
    ("гирлянда", PROFILE_BUILDING_LIGHTS),
    # Auto accessories (before generic auto parts)
    ("площадк", PROFILE_WINCH_PLATE),
    ("лебедк", PROFILE_WINCH_GEAR),
    ("лебёдк", PROFILE_WINCH_GEAR),
    ("стяжки, станины", PROFILE_WINCH_GEAR),
    ("шакл", PROFILE_WINCH_GEAR),
    ("цепи противоскольж", PROFILE_WINCH_GEAR),
    ("трос стальной", PROFILE_WINCH_GEAR),
    ("паракорд", PROFILE_WINCH_GEAR),
    ("titanstraps", PROFILE_WINCH_GEAR),
    ("шноркел", PROFILE_SNORKEL),
    ("раптор", PROFILE_BODY),
    ("канистр", PROFILE_CANISTERS),
    ("манометр", PROFILE_CABIN),
    ("подставки (опора) под автомобиль", PROFILE_WINCH_GEAR),
    ("светодиодные фары", PROFILE_EXTRA_LIGHT),
    ("колпак", PROFILE_CAPS),
    ("диск стальн", PROFILE_RIMS),
    ("диски стальн", PROFILE_RIMS),
    ("диск штампован", PROFILE_RIMS),
    ("защита картера", PROFILE_ENGINE_PROTECTION),
    ("защита кпп", PROFILE_ENGINE_PROTECTION),
    ("для картера", PROFILE_ENGINE_PROTECTION),
    ("вспышка", PROFILE_FLASHES),
    ("зонт просветный", PROFILE_STUDIO_LIGHTS),
    ("кулер", PROFILE_PC_COOLING),
    ("ice blade", PROFILE_PC_COOLING),
    # Auto spare parts
    ("колодк", PROFILE_BRAKES),
    ("диск тормозн", PROFILE_BRAKES),
    ("суппорт", PROFILE_BRAKES),
    ("трос ручника", PROFILE_BRAKES),
    ("защита тормозной", PROFILE_BRAKES),
    ("тормозн", PROFILE_BRAKES),
    ("амортизатор", PROFILE_SUSPENSION),
    ("пружин", PROFILE_SUSPENSION),
    ("проставк", PROFILE_SUSPENSION),
    ("рычаг", PROFILE_SUSPENSION),
    ("ступиц", PROFILE_SUSPENSION),
    ("опора шаровая", PROFILE_SUSPENSION),
    ("тяга стабилизатора", PROFILE_SUSPENSION),
    ("стабилизатора", PROFILE_SUSPENSION),
    ("втулк", PROFILE_SUSPENSION),
    ("панара", PROFILE_SUSPENSION),
    ("боди лифт", PROFILE_SUSPENSION),
    ("опорный подшипник", PROFILE_SUSPENSION),
    ("подшипник ступицы", PROFILE_SUSPENSION),
    ("радиатор", PROFILE_COOLING),
    ("вентилятор охлаждения", PROFILE_COOLING),
    ("вентилятор радиатора", PROFILE_COOLING),
    ("вентилятор отопителя", PROFILE_COOLING),
    ("муфта вентилятора", PROFILE_COOLING),
    ("кожух вентилятора", PROFILE_COOLING),
    ("модуль управления вентилятором", PROFILE_COOLING),
    ("термостат", PROFILE_COOLING),
    ("помпа", PROFILE_COOLING),
    ("водяной насос", PROFILE_COOLING),
    ("патрубк", PROFILE_COOLING),
    ("сцеплени", PROFILE_TRANSMISSION),
    ("шрус", PROFILE_TRANSMISSION),
    ("приводы и ступицы", PROFILE_TRANSMISSION),
    ("фильтр акпп", PROFILE_TRANSMISSION),
    ("подшипник выжимной", PROFILE_TRANSMISSION),
    ("насос топливн", PROFILE_FUEL),
    ("провода высоковольтн", PROFILE_ELECTRICS),
    ("катушка зажигания", PROFILE_ELECTRICS),
    ("датчик кислорода", PROFILE_ELECTRICS),
    ("датчик массового", PROFILE_ELECTRICS),
    ("датчик автомобильный", PROFILE_ELECTRICS),
    ("предохранител", PROFILE_ELECTRICS),
    ("штатная оптика", PROFILE_OEM_LIGHTS),
    ("прокладка гбц", PROFILE_ENGINE),
    ("ремкомплект грм", PROFILE_ENGINE),
    ("сальник", PROFILE_ENGINE),
    ("шкив", PROFILE_ENGINE),
    ("ремень поликлиновый", PROFILE_ENGINE),
    ("коллектор", PROFILE_ENGINE),
    ("рассухариватель", PROFILE_ENGINE),
)


DEFAULT_PROFILE = PROFILE_FASTENERS

# Auto spare-part leaves where Condition=Новое requires Brand + OEM.
SPARE_PART_SLUGS: frozenset[str] = frozenset(
    {
        "tormoznaia_sistema_5539",
        "podveska",
        "sistema_oxlazdeniia",
        "transmissiia_i_privod",
        "dvigatel",
        "toplivnaia_i_vyxlopnaia_sistemy",
        "elektrooborudovanie",
        "kuzov",
        "rulevoe_upravlenie",
        "salon",
        "avtosvet",
        "akkumuliatory_5530",
        "stekla",
    }
)

_BRAND_CATALOG_PATH = RESOURCE_ROOT / "data" / "avito_values_brand_zapchasti.json"
_brand_catalog_cache: dict[str, str] | None = None

# Manual aliases when CSV casing / spelling differs from Avito catalog.
BRAND_ALIASES: dict[str, str] = {
    "runva": "Runva",
    "viair": "Viair",
    "ironman": "Ironman",
    "off-road wheels": "OFF-ROAD Wheels",
    "offroad wheels": "OFF-ROAD Wheels",
    "off-roadwheels": "OFF-ROAD Wheels",
    "волжский подшипниковый завод": "ГПЗ-15 (Волжский подшипниковый завод)",
    "впз": "ГПЗ-15 (Волжский подшипниковый завод)",
}


def _load_brand_catalog() -> dict[str, str]:
    """Return casefold(brand) → exact Avito catalog Brand value."""
    global _brand_catalog_cache
    if _brand_catalog_cache is not None:
        return _brand_catalog_cache
    mapping: dict[str, str] = {}
    if _BRAND_CATALOG_PATH.exists():
        data = json.loads(_BRAND_CATALOG_PATH.read_text(encoding="utf-8"))
        for item in data.get("values") or []:
            value = item.get("value") if isinstance(item, dict) else item
            if value:
                mapping[str(value).casefold()] = str(value)
    _brand_catalog_cache = mapping
    return mapping


def resolve_avito_brand(raw: str | None) -> str | None:
    """Map CSV brand/manufacturer to an official Avito Brand catalog value."""
    if not raw or not str(raw).strip():
        return None
    text = str(raw).strip()
    alias = BRAND_ALIASES.get(text.casefold())
    if alias:
        return alias
    catalog = _load_brand_catalog()
    if text.casefold() in catalog:
        return catalog[text.casefold()]
    # Compact match without spaces/hyphens.
    compact = re.sub(r"[\s\-]+", "", text).casefold()
    for key, value in catalog.items():
        if re.sub(r"[\s\-]+", "", key) == compact:
            return value
    return None


def sanitize_oem(raw: str | None) -> str | None:
    """Clean one OEM part number: Latin letters, digits, hyphen; max 50 chars."""
    if not raw or not str(raw).strip():
        return None
    cleaned = re.sub(r"[^A-Za-z0-9\-]", "", str(raw).strip())
    cleaned = cleaned.strip("-")
    if len(cleaned) < 2:
        return None
    return cleaned[:50]


def extract_oem_numbers(raw: str | None) -> list[str]:
    """Parse OEM part numbers from analogs list / description text."""
    if not raw or not str(raw).strip():
        return []
    text = html.unescape(str(raw))
    text = re.sub(r"<[^>]+>", " ", text)
    # Prefer the list after «оригинальных запчастей: …»
    m = re.search(
        r"оригинальн\w*\s+запчаст\w*\s*:\s*(.+?)(?:\.|$|Подходит)",
        text,
        flags=re.I | re.S,
    )
    if m:
        text = m.group(1)
    out: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"[,;\s]+", text):
        token = sanitize_oem(part)
        if not token or token in seen:
            continue
        # Skip obvious shop SKUs that are not OEM numbers when mixed in free text
        # (kept if they are the only fallback later).
        seen.add(token)
        out.append(token)
    return out


def resolve_spare_part_numbers(row: Mapping[str, str]) -> tuple[str | None, bool]:
    """Pick Avito OEM number (part number), not seller/manufacturer article code.

    Returns (oem, is_analog).
    """
    analogs = _first_nonempty(
        row,
        (
            "Параметр: Аналоги",
            "Параметр: OEM",
            "Параметр: Номер OEM",
            "Параметр: Номер детали OEM",
        ),
    )
    numbers = extract_oem_numbers(analogs)
    if not numbers:
        desc = _first_nonempty(row, ("Описание", "Дополнительное описание"))
        numbers = extract_oem_numbers(desc)
    if numbers:
        return numbers[0], True

    # Last resort only — required for Condition=Новое when no OEM list exists.
    fallback = sanitize_oem(
        _first_nonempty(
            row,
            (
                "Параметр: Артикул производителя",
                "Артикул",
                "ID товара",
                "ID варианта",
            ),
        )
    )
    return fallback, False


# Titles/tips that must not be uploaded (Avito has no leaf / policy risk).
# Avoid short substrings that false-positive (e.g. "анальн" inside "канальный").
SKIP_NEEDLES: tuple[str, ...] = (
    "анальная",
    "анальны",
    "anal plug",
    "вибратор",
    "вибростимулятор",
    "дилдо",
    "dildo",
    "cock ring",
    "лассо с",
    "секс игр",
    "интимн",
)


@dataclass(frozen=True, slots=True)
class FeedConfig:
    """Defaults that are missing from the InSales CSV."""

    address: str = "Москва, Волоколамское ш., 112к1с2"
    contact_phone: str = "+7 901 182 00 50"
    condition: str = "Новое"
    ad_type: str = "Товар приобретен на продажу"
    skip_zero_stock: bool = False
    profile_rules: tuple[tuple[str, CategoryProfile], ...] = DEFAULT_PROFILE_RULES
    default_profile: CategoryProfile = DEFAULT_PROFILE
    # Deprecated alias kept for older tests/CLI — unused by resolve_profile.
    default_category: str = "Спорт и отдых"
    category_rules: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class AvitoAd:
    id: str
    title: str
    description: str
    price: int
    category: str
    address: str
    condition: str
    contact_phone: str
    image_urls: tuple[str, ...] = ()
    brand: str | None = None
    stock: int | None = None
    profile_slug: str = ""
    extra: dict[str, str] = field(default_factory=dict)


class ConversionError(ValueError):
    pass


_INLINE_HTML_TAGS = frozenset(
    {"span", "strong", "em", "b", "i", "a", "u", "font", "label", "small", "mark"}
)
_BLOCK_HTML_TAGS = frozenset(
    {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"}
)


def _flatten_html_tables(soup: BeautifulSoup) -> None:
    """Turn ``<tr><td>Label</td><td>Value</td></tr>`` into ``Label: Value`` lines.

    Without this, adjacent table cells are concatenated: ``ЦветЧерный``.
    """
    for tr in soup.find_all("tr"):
        cells = tr.find_all(["td", "th"])
        if not cells:
            continue
        parts = [c.get_text(" ", strip=True).replace("\xa0", " ") for c in cells]
        parts = [re.sub(r"\s+", " ", p).strip() for p in parts]
        label = parts[0] if parts else ""
        value = " ".join(p for p in parts[1:] if p).strip()
        if label and value:
            line = f"{label}: {value}"
        elif label:
            # Empty value (e.g. «Серия») — keep label only if useful, else drop row.
            line = label if len(parts) == 1 else ""
        else:
            line = value
        tr.clear()
        if line:
            tr.append(line)
        else:
            tr.decompose()


def html_to_text(raw: str) -> str:
    """Strip HTML / entities to plain text suitable for Avito Description.

    InSales sometimes wraps every word in ``<span class="Markdown-Word">``.
    Those must be unwrapped, otherwise ``get_text(separator="\\n")`` puts each
    word on its own line.
    """
    if not raw or not raw.strip():
        return ""
    text = html.unescape(raw)
    # Skip BeautifulSoup when there are no tags (avoids filename false-positives).
    if "<" not in text and ">" not in text:
        text = text.replace("\xa0", " ")
        return re.sub(r"[ \t]{2,}", " ", text).strip()
    soup = BeautifulSoup(text, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    _flatten_html_tables(soup)
    # Unwrap inline tags so words stay on one line (Markdown-Word etc.).
    for tag in soup.find_all(list(_INLINE_HTML_TAGS)):
        tag.unwrap()
    # Keep paragraph / list structure as newlines.
    for tag in soup.find_all(list(_BLOCK_HTML_TAGS)):
        tag.append("\n")
    text = soup.get_text(separator="", strip=False)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def format_description(*, article: str, body: str, title: str) -> str:
    """Build Avito description with article prefix for easy identification."""
    text = (body or "").strip() or (title or "").strip()
    article = (article or "").strip()
    if not article:
        return text
    # Avoid duplicating if body already starts with the same article line.
    head = text.split("\n", 1)[0].strip().casefold()
    if head in {article.casefold(), f"артикул: {article}".casefold()}:
        return text
    return f"Артикул: {article}\n\n{text}"


def parse_image_urls(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    urls: list[str] = []
    for part in re.split(r"[\s,;]+", raw.strip()):
        if part.startswith("http://") or part.startswith("https://"):
            urls.append(part)
    seen: set[str] = set()
    unique: list[str] = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            unique.append(u)
    return tuple(unique)


def parse_price(raw: str | None) -> int:
    if raw is None or not str(raw).strip():
        raise ConversionError("empty price")
    cleaned = str(raw).strip().replace(" ", "").replace("\xa0", "").replace(",", ".")
    try:
        value = float(cleaned)
    except ValueError as exc:
        raise ConversionError(f"invalid price: {raw!r}") from exc
    if value < 0:
        raise ConversionError(f"negative price: {raw!r}")
    return int(round(value))


def parse_stock(raw: str | None) -> int | None:
    if raw is None or not str(raw).strip():
        return None
    cleaned = str(raw).strip().replace(" ", "").replace(",", ".")
    try:
        return int(float(cleaned))
    except ValueError:
        return None


def _haystack_from_row(
    *,
    title: str,
    tip: str,
    tip_tovar: str,
    wb: str = "",
    ozon: str = "",
) -> str:
    haystack = " ".join(part for part in (tip_tovar, tip, title, wb, ozon) if part).lower()
    return html.unescape(haystack).replace("&gt;", " ")


def should_skip_product(*, title: str, tip: str, tip_tovar: str) -> bool:
    hay = _haystack_from_row(title=title, tip=tip, tip_tovar=tip_tovar)
    return any(n in hay for n in SKIP_NEEDLES)


def resolve_profile(
    *,
    title: str,
    tip: str,
    tip_tovar: str,
    config: FeedConfig,
    wb: str = "",
    ozon: str = "",
) -> CategoryProfile:
    haystack = _haystack_from_row(
        title=title, tip=tip, tip_tovar=tip_tovar, wb=wb, ozon=ozon
    )
    for needle, profile in config.profile_rules:
        if needle.lower() in haystack:
            return profile
    return config.default_profile


def resolve_category(
    *,
    title: str,
    tip: str,
    tip_tovar: str,
    config: FeedConfig,
) -> str:
    """Return Avito <Category> value (top-level) for the matched profile."""
    return resolve_profile(
        title=title, tip=tip, tip_tovar=tip_tovar, config=config
    ).tags["Category"]


def _first_nonempty(row: Mapping[str, str], keys: Sequence[str]) -> str:
    for key in keys:
        value = (row.get(key) or "").strip()
        if value:
            return value
    return ""


def _refine_profile_tags(
    profile: CategoryProfile,
    *,
    title: str,
    tip: str,
    row: Mapping[str, str],
) -> dict[str, str]:
    """Adjust profile tags for product-specific required enums."""
    tags = dict(profile.tags)
    blob = f"{tip} {title}".lower()

    if profile.slug == "transmissiia_i_privod":
        if "шрус" in blob or "привод" in blob or "ступиц" in tip.lower():
            tags["TransmissionSparePartType"] = "Приводные валы, полуоси и ШРУСы"
        elif "акпп" in blob or "фильтр" in blob:
            tags["TransmissionSparePartType"] = "Система смазки и охлаждения КПП"
        else:
            tags["TransmissionSparePartType"] = "Сцепление"

    if profile.slug == "silovye_bampery_i_porogi":
        if "лебед" in blob or "лебёд" in blob or "площадк" in blob:
            tags["ProtectionType"] = "Площадка под лебедку"
        elif "порог" in blob:
            tags["ProtectionType"] = "Пороги силовые"
        elif "задн" in blob and "бампер" in blob:
            tags["ProtectionType"] = "Задний бампер"
        elif "передн" in blob and "бампер" in blob:
            tags["ProtectionType"] = "Передний бампер"

    if profile.slug == "diski":
        if "штамп" in blob or "стальн" in blob:
            tags["RimType"] = "Штампованные"
        elif "лит" in blob:
            tags["RimType"] = "Литые"
        # diameter from title like 8xR16 / R13 / 7,5xR17
        m = re.search(r"[Rr](\d{2})", title)
        if m:
            tags["RimDiameter"] = m.group(1)
        # PCD like 5x165.1 or 4x98/60.1 or 6x139,7
        pcd = re.search(
            r"(\d)\s*[xх]\s*(\d+[.,]?\d*)\s*(?:/\s*(\d+[.,]?\d*))?",
            title.replace(",", "."),
        )
        if pcd:
            tags["RimBolts"] = pcd.group(1)
            tags["RimBoltsDiameter"] = pcd.group(2).replace(",", ".")
            if pcd.group(3):
                tags["RimDIA"] = pcd.group(3).replace(",", ".")
        # d125 / d110
        dia = re.search(r"\bd\s*(\d+[.,]?\d*)", title, re.I)
        if dia:
            tags["RimDIA"] = dia.group(1).replace(",", ".")
        # ET-24 / ET+25 / ET29
        et = re.search(r"ET\s*([+-]?\d+[.,]?\d*)", title, re.I)
        if et:
            tags["RimOffset"] = et.group(1).replace(",", ".").lstrip("+")
        width = _first_nonempty(row, ("Параметр: Ширина диска",))
        if width:
            tags["RimWidth"] = width.replace(",", ".")
        else:
            wm = re.search(r"(\d+[.,]?\d*)\s*[xх]\s*[Rr]\d{2}", title.replace(",", "."))
            if wm:
                tags["RimWidth"] = wm.group(1)

    if profile.slug == "kolpaki":
        m = re.search(r"[Rr](\d{2})", title)
        if m:
            tags["RimDiameter"] = m.group(1)

    if profile.slug == "kabeli_i_provoda":
        if "витая" in blob:
            tags["DeviceType"] = "Витая пара"
            tags["CoresNumber"] = "4"
            tags["CoreSection"] = "0.5"
        else:
            tags["DeviceType"] = "Другой"
            tags.setdefault("CoreSection", "1.5")
        tags.setdefault("PackageQuantity", "1")

    if profile.slug == "samorezy":
        tags.setdefault("Diameter", "3.5")
        tags.setdefault("Length", "16")
        tags.setdefault("QuantityPerPackage", "100")
        tags.setdefault("PackageWeight", "0.5")
        tags.setdefault("MinSalePackage", "1")

    brand_raw = _first_nonempty(row, ("Параметр: Бренд", "Параметр: Производитель"))
    if brand_raw and profile.slug in {
        "pricely_i",
        "multituly",
        "dreli_i_shurupovyorty",
        "tiski_i_strubciny",
        "dlya_kartera_i_kpp",
        "kuzov",
    }:
        tags["Brand"] = brand_raw
    elif profile.slug in {"tiski_i_strubciny", "dlya_kartera_i_kpp"} and "Brand" not in tags:
        tags["Brand"] = "NoName"

    # New auto parts require Brand (catalog) + OEM part number (not seller SKU).
    if profile.slug in SPARE_PART_SLUGS:
        brand = resolve_avito_brand(brand_raw)
        if brand:
            tags["Brand"] = brand
        oem, is_analog = resolve_spare_part_numbers(row)
        if oem:
            tags["OEM"] = oem
        if is_analog:
            tags["Originality"] = "Аналог"
            tags["OriginalOEM"] = oem

    return tags


def row_to_ad(row: Mapping[str, str], config: FeedConfig) -> AvitoAd | None:
    """Convert one InSales CSV row to AvitoAd. Returns None if row should be skipped."""
    stock = parse_stock(row.get("Остаток"))
    if config.skip_zero_stock and stock is not None and stock <= 0:
        return None

    ad_id = _first_nonempty(row, ("Артикул", "ID товара", "Внешний ID", "ID варианта"))
    if not ad_id:
        raise ConversionError("row has no Id (Артикул / ID товара)")

    title = _first_nonempty(row, ("Название товара или услуги", "Тег title"))
    if not title:
        raise ConversionError(f"row {ad_id}: empty title")

    description = format_description(
        article=ad_id,
        body=html_to_text(
            _first_nonempty(row, ("Описание", "Дополнительное описание"))
        ),
        title=title,
    )

    price = parse_price(row.get("Себестоимость"))
    images = parse_image_urls(row.get("Изображения") or row.get("Изображения варианта"))
    tip = html.unescape(_first_nonempty(row, ("Параметр: Тип",)))
    tip_tovar = _first_nonempty(row, ("Параметр: Тип товара",))
    brand = _first_nonempty(row, ("Параметр: Бренд", "Параметр: Производитель"))
    wb = _first_nonempty(row, ("Параметр: Категория товара в Wildberries",))
    ozon = _first_nonempty(row, ("Параметр: Категория товара в OZON",))

    if should_skip_product(title=title, tip=tip, tip_tovar=tip_tovar):
        return None

    profile = resolve_profile(
        title=title,
        tip=tip,
        tip_tovar=tip_tovar,
        config=config,
        wb=wb,
        ozon=ozon,
    )
    tags = _refine_profile_tags(profile, title=title, tip=tip, row=row)

    if "AdType" in tags:
        tags["AdType"] = config.ad_type
    if "Condition" in tags:
        tags["Condition"] = config.condition
    if stock is not None and "Availability" in tags:
        tags["Availability"] = "В наличии" if stock > 0 else "Под заказ"

    category = tags.pop("Category")
    condition = tags.pop("Condition", config.condition)
    extra = dict(tags)

    return AvitoAd(
        id=ad_id,
        title=title[:50] if len(title) > 50 else title,
        description=description[:7500],
        price=price,
        category=category,
        address=config.address,
        condition=condition,
        contact_phone=config.contact_phone,
        image_urls=images,
        brand=brand or None,
        stock=stock,
        profile_slug=profile.slug,
        extra=extra,
    )


def detect_csv_format(path: Path) -> tuple[str, str]:
    """Return (encoding, delimiter) for an InSales export."""
    raw = path.read_bytes()[:4]
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        encoding = "utf-16"
    elif raw.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8-sig"
    else:
        # Prefer utf-8; fall back to utf-16 if decode looks broken.
        try:
            sample = path.read_bytes()[:4096].decode("utf-8")
            encoding = "utf-8-sig" if sample.startswith("\ufeff") else "utf-8"
        except UnicodeDecodeError:
            encoding = "utf-16"

    text = path.read_text(encoding=encoding)
    header = text.splitlines()[0] if text else ""
    if header.count("\t") >= header.count(";") and "\t" in header:
        delimiter = "\t"
    else:
        delimiter = ";"
    return encoding, delimiter


def iter_insales_rows(path: Path | str) -> Iterator[dict[str, str]]:
    path = Path(path)
    encoding, delimiter = detect_csv_format(path)
    with path.open("r", encoding=encoding, newline="") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        for row in reader:
            yield {k: (v if v is not None else "") for k, v in row.items() if k}


# Columns needed for GUI products + mapped feed XML.
INSALES_FEED_COLUMNS: tuple[str, ...] = (
    "ID товара",
    "ID варианта",
    "Внешний ID",
    "Название товара или услуги",
    "Тег title",
    "Описание",
    "Дополнительное описание",
    "Изображения",
    "Изображения варианта",
    "Артикул",
    "Цена продажи",
    "Себестоимость",
    "Остаток",
    "Параметр: Тип",
    "Параметр: Тип товара",
    "Параметр: Бренд",
    "Параметр: Производитель",
    "Параметр: Артикул производителя",
    "Параметр: OEM",
    "Параметр: Аналоги",
    "Параметр: Категория товара в Wildberries",
    "Параметр: Категория товара в OZON",
)


def _normalize_cell(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.casefold() in {"nan", "none", "nat"}:
        return ""
    # Excel often stores ints as floats: 12345.0
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".", 1)[0]
    return text


def iter_insales_xlsx_rows(path: Path | str) -> Iterator[dict[str, str]]:
    """Yield InSales-like row dicts from an .xlsx export (first non-empty sheet)."""
    import pandas as pd

    path = Path(path)
    xl = pd.ExcelFile(path)
    sheet = xl.sheet_names[0]
    for name in xl.sheet_names:
        probe = pd.read_excel(path, sheet_name=name, usecols=[0], dtype=str)
        if len(probe.index) > 0:
            sheet = name
            break

    header = pd.read_excel(path, sheet_name=sheet, nrows=0)
    usecols = [c for c in INSALES_FEED_COLUMNS if c in header.columns]
    if "Название товара или услуги" not in usecols and "Название товара или услуги" in header.columns:
        usecols.append("Название товара или услуги")
    if not usecols:
        # Fallback: read all columns (slow on huge exports).
        df = pd.read_excel(path, sheet_name=sheet, dtype=str)
    else:
        df = pd.read_excel(path, sheet_name=sheet, dtype=str, usecols=usecols)

    for _, series in df.iterrows():
        row = {str(k): _normalize_cell(v) for k, v in series.items() if k is not None}
        yield row


def iter_insales_table(path: Path | str) -> Iterator[dict[str, str]]:
    """CSV or XLSX InSales export → row dicts."""
    path = Path(path)
    suffix = path.suffix.casefold()
    if suffix in {".xlsx", ".xlsm"}:
        yield from iter_insales_xlsx_rows(path)
    elif suffix == ".csv":
        yield from iter_insales_rows(path)
    else:
        raise ConversionError(f"unsupported catalog format: {path.suffix}")


def convert_rows(
    rows: Iterable[Mapping[str, str]],
    config: FeedConfig | None = None,
    *,
    limit: int | None = None,
) -> list[AvitoAd]:
    cfg = config or FeedConfig()
    ads: list[AvitoAd] = []
    for row in rows:
        ad = row_to_ad(row, cfg)
        if ad is None:
            continue
        ads.append(ad)
        if limit is not None and len(ads) >= limit:
            break
    return ads


def convert_csv(
    path: Path | str,
    config: FeedConfig | None = None,
    *,
    limit: int | None = None,
) -> list[AvitoAd]:
    return convert_rows(iter_insales_table(path), config=config, limit=limit)


def _mapping_fields(entry: Mapping[str, Any]) -> dict[str, str]:
    raw = entry.get("fields") if isinstance(entry, dict) else None
    if not isinstance(raw, dict):
        return {}
    return {
        str(k).strip(): str(v).strip()
        for k, v in raw.items()
        if str(k).strip() and str(v).strip()
    }


def row_to_ad_from_mapping(
    row: Mapping[str, str],
    entry: Mapping[str, Any],
    config: FeedConfig,
) -> AvitoAd | None:
    """Build AvitoAd using GUI mapping {path, slug, fields} instead of keyword profiles."""
    stock = parse_stock(row.get("Остаток"))
    if config.skip_zero_stock and stock is not None and stock <= 0:
        return None

    ad_id = _first_nonempty(row, ("Артикул", "ID товара", "Внешний ID", "ID варианта"))
    if not ad_id:
        raise ConversionError("row has no Id (Артикул / ID товара)")

    title = _first_nonempty(row, ("Название товара или услуги", "Тег title"))
    if not title:
        raise ConversionError(f"row {ad_id}: empty title")

    tip = html.unescape(_first_nonempty(row, ("Параметр: Тип",)))
    tip_tovar = _first_nonempty(row, ("Параметр: Тип товара",))
    if should_skip_product(title=title, tip=tip, tip_tovar=tip_tovar):
        return None

    fields = _mapping_fields(entry)
    path = str(entry.get("path") or "").strip()
    slug = str(entry.get("slug") or "").strip()
    category = (fields.get("Category") or "").strip()
    if not category and path:
        category = path.split(" / ", 1)[0].strip()
    if not category:
        raise ConversionError(f"row {ad_id}: mapping has no Category")

    description = format_description(
        article=ad_id,
        body=html_to_text(
            _first_nonempty(row, ("Описание", "Дополнительное описание"))
        ),
        title=title,
    )
    price = parse_price(row.get("Себестоимость"))
    images = parse_image_urls(row.get("Изображения") or row.get("Изображения варианта"))
    brand = fields.get("Brand") or _first_nonempty(
        row, ("Параметр: Бренд", "Параметр: Производитель")
    )

    tags = dict(fields)
    tags.pop("Category", None)
    tags["AdType"] = tags.get("AdType") or config.ad_type
    condition = tags.pop("Condition", None) or config.condition
    if stock is not None:
        tags["Availability"] = "В наличии" if stock > 0 else "Под заказ"
    # Drop empties
    extra = {k: v for k, v in tags.items() if str(v).strip()}

    return AvitoAd(
        id=ad_id,
        title=title[:50] if len(title) > 50 else title,
        description=description[:7500],
        price=price,
        category=category,
        address=config.address,
        condition=condition,
        contact_phone=config.contact_phone,
        image_urls=images,
        brand=brand or None,
        stock=stock,
        profile_slug=slug,
        extra=extra,
    )


def convert_with_mapping(
    path: Path | str,
    mappings: Mapping[str, Any],
    config: FeedConfig | None = None,
    *,
    limit: int | None = None,
    require_complete: bool = True,
) -> tuple[list[AvitoAd], dict[str, int]]:
    """Convert catalog file using name→mapping entries from category_mapping.json."""
    from app.gui.category_assist import is_mapping_complete

    cfg = config or FeedConfig()
    ads: list[AvitoAd] = []
    stats = {
        "rows": 0,
        "written": 0,
        "skipped_no_name": 0,
        "skipped_unmapped": 0,
        "skipped_incomplete": 0,
        "skipped_policy": 0,
        "errors": 0,
    }
    for row in iter_insales_table(path):
        stats["rows"] += 1
        name = (row.get("Название товара или услуги") or row.get("Тег title") or "").strip()
        if not name:
            stats["skipped_no_name"] += 1
            continue
        entry = mappings.get(name)
        if not isinstance(entry, dict) or not (entry.get("path") or "").strip():
            stats["skipped_unmapped"] += 1
            continue
        if require_complete:
            ok = is_mapping_complete(
                path=str(entry.get("path") or ""),
                slug=str(entry.get("slug") or ""),
                fields=_mapping_fields(entry),
            )
            if not ok:
                stats["skipped_incomplete"] += 1
                continue
        try:
            ad = row_to_ad_from_mapping(row, entry, cfg)
        except ConversionError:
            stats["errors"] += 1
            continue
        if ad is None:
            stats["skipped_policy"] += 1
            continue
        ads.append(ad)
        stats["written"] += 1
        if limit is not None and len(ads) >= limit:
            break
    return ads, stats


def ads_to_xml_element(ads: Sequence[AvitoAd]) -> Element:
    root = Element("Ads", {"formatVersion": "3", "target": "Avito.ru"})
    for ad in ads:
        node = SubElement(root, "Ad")
        SubElement(node, "Id").text = ad.id
        SubElement(node, "Address").text = ad.address
        SubElement(node, "Category").text = ad.category
        SubElement(node, "Title").text = ad.title
        desc = SubElement(node, "Description")
        desc.text = ad.description
        SubElement(node, "Price").text = str(ad.price)
        SubElement(node, "Condition").text = ad.condition
        SubElement(node, "ContactPhone").text = ad.contact_phone
        if ad.image_urls:
            images = SubElement(node, "Images")
            for url in ad.image_urls:
                SubElement(images, "Image", {"url": url})
        for key, value in ad.extra.items():
            SubElement(node, key).text = value
    return root


def _escape_cdata(text: str) -> str:
    """Prevent premature CDATA close (Avito still accepts split CDATA sections)."""
    return text.replace("]]>", "]]]]><![CDATA[>")


def description_to_avito_html(text: str) -> str:
    """Build Avito-allowed HTML for Description CDATA (p / br only as needed).

    Each non-empty line becomes its own ``<p>`` so characteristics stay readable,
    matching the InSales source layout.
    """
    text = (text or "").strip()
    if not text:
        return ""
    lines: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        for line in block.split("\n"):
            line = line.strip()
            if line:
                lines.append(line)
    parts: list[str] = []
    for line in lines:
        safe = html.escape(line, quote=False)
        parts.append(f"<p>{safe}</p>")
    # Join without extra newlines: Avito also turns bare \\n into <br> inside CDATA.
    return "".join(parts)


def serialize_ads_xml(ads: Sequence[AvitoAd]) -> str:
    """Serialize feed XML with Description values in CDATA + HTML paragraphs."""
    root = ads_to_xml_element(ads)
    from xml.etree.ElementTree import indent

    indent(root, space="  ")
    tokens: dict[str, str] = {}
    for index, desc in enumerate(root.iter("Description")):
        if not desc.text:
            continue
        token = f"__AVITO_DESC_CDATA_{index}__"
        tokens[token] = _escape_cdata(description_to_avito_html(desc.text))
        desc.text = token

    xml = tostring(root, encoding="unicode")
    if not xml.startswith("<?xml"):
        xml = "<?xml version='1.0' encoding='utf-8'?>\n" + xml
    for token, payload in tokens.items():
        xml = xml.replace(
            f"<Description>{token}</Description>",
            f"<Description><![CDATA[{payload}]]></Description>",
            1,
        )
    return xml


def write_xml(ads: Sequence[AvitoAd], path: Path | str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(serialize_ads_xml(ads), encoding="utf-8")
    return path


def xml_to_string(ads: Sequence[AvitoAd]) -> str:
    return serialize_ads_xml(ads)


def config_from_env() -> FeedConfig:
    """Feed address/phone: GUI settings state first, then .env if present."""
    address = ""
    phone = ""
    try:
        from app.gui.settings_store import load_settings

        settings = load_settings()
        address = (settings.get("AVITO_FEED_ADDRESS") or "").strip()
        phone = (settings.get("AVITO_FEED_PHONE") or "").strip()
    except Exception:  # noqa: BLE001
        pass
    if not address or not phone:
        from dotenv import load_dotenv

        load_dotenv()
        address = address or os.getenv("AVITO_FEED_ADDRESS", "")
        phone = phone or os.getenv("AVITO_FEED_PHONE", "")
    return FeedConfig(
        address=address or FeedConfig.address,
        contact_phone=phone or FeedConfig.contact_phone,
    )


def main(argv: Sequence[str] | None = None) -> int:
    import argparse
    from collections import Counter

    parser = argparse.ArgumentParser(description="Convert InSales CSV to Avito XML feed")
    parser.add_argument("csv_path", type=Path, help="Path to InSales CSV (; or tab)")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("output/avito_feed.xml"),
        help="Output XML path",
    )
    parser.add_argument("-n", "--limit", type=int, default=None, help="Max ads to convert")
    parser.add_argument("--address", default=None)
    parser.add_argument("--phone", default=None)
    parser.add_argument(
        "--ad-type",
        default="Товар приобретен на продажу",
        help="Avito AdType for store listings",
    )
    parser.add_argument(
        "--skip-zero-stock",
        action="store_true",
        help="Skip rows with Остаток <= 0",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    base = config_from_env()
    config = FeedConfig(
        address=args.address or base.address,
        contact_phone=args.phone or base.contact_phone,
        ad_type=args.ad_type,
        skip_zero_stock=args.skip_zero_stock,
    )
    ads = convert_csv(args.csv_path, config=config, limit=args.limit)
    out = write_xml(ads, args.output)
    by_slug = Counter(ad.profile_slug for ad in ads)
    by_cat = Counter(ad.category for ad in ads)
    print(f"Wrote {len(ads)} ads → {out}")
    print("Profiles:")
    for slug, n in by_slug.most_common():
        print(f"  {n:4d}  {slug}")
    print("Categories:")
    for cat, n in by_cat.most_common():
        print(f"  {n:4d}  {cat}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
