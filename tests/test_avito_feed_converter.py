"""Tests for InSales CSV → Avito Autoload XML converter."""
from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from app.avito_feed_converter import (
    FeedConfig,
    ConversionError,
    PROFILE_BRAKES,
    PROFILE_MICROSCOPES,
    PROFILE_SIGHT_ACCESSORIES,
    PROFILE_TOURISM_LIGHTS,
    PROFILE_WINCH_PLATE,
    convert_csv,
    convert_rows,
    detect_csv_format,
    html_to_text,
    parse_image_urls,
    parse_price,
    resolve_category,
    resolve_profile,
    row_to_ad,
    write_xml,
    xml_to_string,
)


FIXTURE_HEADER = (
    "ID товара;Название товара или услуги;Дополнительное описание;Описание;"
    "Изображения;Артикул;Цена продажи;Остаток;"
    "Параметр: Бренд;Параметр: Производитель;Параметр: Тип;Параметр: Тип товара"
)


def _write_csv(path: Path, rows: list[str]) -> Path:
    path.write_text(FIXTURE_HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return path


def test_html_to_text_strips_tags_and_entities():
    raw = "<p>Кронштейн&nbsp;<strong>Pulsar</strong></p><script>x()</script>"
    assert html_to_text(raw) == "Кронштейн Pulsar"


def test_html_to_text_unwraps_markdown_word_spans():
    raw = (
        '<p><strong><span class="Markdown-Word">ПРЕДУПРЕЖДЕНИЕ.</span></strong>'
        '<span class="Markdown-Word"> Повреждения,</span>'
        '<span class="Markdown-Word"> вызванные</span>'
        '<span class="Markdown-Word"> разгоном.</span></p>'
        "<p>Производитель: GigaByte.</p>"
    )
    text = html_to_text(raw)
    assert "ПРЕДУПРЕЖДЕНИЕ. Повреждения, вызванные разгоном." in text
    assert "\nПовреждения," not in text
    assert "Производитель: GigaByte." in text


def test_html_to_text_table_cells_not_glued():
    raw = (
        "Заголовок<br><table>"
        "<tr><td>Способ монтажа</td><td>Скрытой установки</td></tr>"
        "<tr><td>Цвет</td><td>Черный</td></tr>"
        "<tr><td>Серия</td><td></td></tr>"
        "</table>"
    )
    text = html_to_text(raw)
    assert "Способ монтажа: Скрытой установки" in text
    assert "Цвет: Черный" in text
    assert "монтажаСкрытой" not in text
    assert "ЦветЧерный" not in text
    assert "Серия" not in text  # empty value dropped


def test_html_to_text_empty():
    assert html_to_text("") == ""
    assert html_to_text("   ") == ""


def test_parse_image_urls_splits_and_dedupes():
    raw = (
        "https://cdn.example/a.jpg https://cdn.example/b.jpg;"
        "https://cdn.example/a.jpg,not-a-url"
    )
    assert parse_image_urls(raw) == (
        "https://cdn.example/a.jpg",
        "https://cdn.example/b.jpg",
    )


def test_parse_price_variants():
    assert parse_price("5925") == 5925
    assert parse_price("5 925") == 5925
    assert parse_price("633,5") == 634
    with pytest.raises(ConversionError):
        parse_price("")
    with pytest.raises(ConversionError):
        parse_price("abc")


def test_spare_parts_require_brand_and_oem():
    row = {
        "Артикул": "GIJ06071",
        "Название товара или услуги": "Диск тормозной GANZ передний с покрытием FORD MONDEO",
        "Описание": "d",
        "Цена продажи": "1000",
        "Остаток": "1",
        "Изображения": "https://cdn.example/a.jpg",
        "Параметр: Тип": "Диск тормозной",
        "Параметр: Тип товара": "",
        "Параметр: Бренд": "GANZ",
        "Параметр: Производитель": "GANZ",
        "Параметр: Артикул производителя": "GIJ06071",
        "Параметр: Аналоги": "020208, 0986478718, 0986479S48",
    }
    ad = row_to_ad(row, FeedConfig())
    assert ad is not None
    assert ad.category == "Запчасти и аксессуары"
    assert ad.extra["SparePartType"] == "Тормозная система"
    assert ad.extra["Brand"] == "GANZ"
    # OEM = part number from analogs, NOT seller/manufacturer article code
    assert ad.extra["OEM"] == "020208"
    assert ad.extra["Originality"] == "Аналог"
    assert ad.extra["OriginalOEM"] == "020208"


def test_sanitize_oem_keeps_latin_digits_hyphen():
    from app.avito_feed_converter import (
        sanitize_oem,
        resolve_avito_brand,
        extract_oem_numbers,
        resolve_spare_part_numbers,
    )

    assert sanitize_oem("SSA-215B") == "SSA-215B"
    assert sanitize_oem("0986478718") == "0986478718"
    assert sanitize_oem("кириллица") is None
    assert extract_oem_numbers("020208, 0986478718, 0986479S48") == [
        "020208",
        "0986478718",
        "0986479S48",
    ]
    assert resolve_avito_brand("ganz") == "GANZ"
    assert resolve_avito_brand("RUNVA") == "Runva"
    oem, is_analog = resolve_spare_part_numbers(
        {
            "Параметр: Аналоги": "020208, 0986478718",
            "Параметр: Артикул производителя": "GIJ06071",
            "Артикул": "GIJ06071",
        }
    )
    assert oem == "020208"
    assert is_analog is True
    cfg = FeedConfig()
    assert resolve_profile(title="Микроскоп Discovery", tip="", tip_tovar="", config=cfg) == PROFILE_MICROSCOPES
    assert resolve_profile(title="x", tip="Кронштейн", tip_tovar="", config=cfg) == PROFILE_SIGHT_ACCESSORIES
    assert resolve_profile(title="Кемпинговый фонарик", tip="", tip_tovar="", config=cfg) == PROFILE_TOURISM_LIGHTS
    assert resolve_profile(title="x", tip="Колодки передние", tip_tovar="", config=cfg) == PROFILE_BRAKES
    assert resolve_profile(title="Площадка РИФ", tip="Площадки под лебедку", tip_tovar="", config=cfg) == PROFILE_WINCH_PLATE
    # Category tag is TOP-level, not leaf name
    assert resolve_category(title="Микроскоп Discovery", tip="", tip_tovar="", config=cfg) == "Оборудование для бизнеса"
    assert resolve_category(title="x", tip="Кронштейн", tip_tovar="", config=cfg) == "Охота и рыбалка"
    assert resolve_category(title="x", tip="Колодки передние", tip_tovar="", config=cfg) == "Запчасти и аксессуары"


def test_detect_csv_format_utf16_tab(tmp_path: Path):
    path = tmp_path / "u16.csv"
    path.write_text("Артикул\tНазвание\nA1\tТовар\n", encoding="utf-16")
    encoding, delimiter = detect_csv_format(path)
    assert encoding == "utf-16"
    assert delimiter == "\t"


def test_row_to_ad_maps_core_and_taxonomy_fields():
    row = {
        "ID товара": "244",
        "Название товара или услуги": "Кронштейн Pulsar Weaver для прицела Digisight EXTRA LONG TITLE THAT SHOULD BE CUT",
        "Описание": "<p>Описание товара</p>",
        "Изображения": "https://cdn.example/1.jpg https://cdn.example/2.jpg",
        "Артикул": "00005924",
        "Цена продажи": "5925",
        "Остаток": "1",
        "Параметр: Бренд": "Pulsar",
        "Параметр: Производитель": "",
        "Параметр: Тип": "Кронштейн",
        "Параметр: Тип товара": "",
    }
    ad = row_to_ad(row, FeedConfig(address="г. Москва", contact_phone="+7 999 111-22-33"))
    assert ad is not None
    assert ad.id == "00005924"
    assert ad.price == 5925
    assert ad.category == "Охота и рыбалка"
    assert ad.profile_slug == "aksessuary_dlya_pricelov"
    assert ad.extra["EquipmentType"] == "Охота"
    assert ad.extra["EquipmentSubType"] == "Аксессуары для прицелов"
    assert ad.extra["AdType"] == "Товар приобретен на продажу"
    assert ad.description == "Артикул: 00005924\n\nОписание товара"
    assert len(ad.image_urls) == 2
    assert len(ad.title) <= 50
    assert ad.address == "г. Москва"


def test_row_to_ad_skips_zero_stock_when_configured():
    row = {
        "Артикул": "A1",
        "Название товара или услуги": "Товар",
        "Описание": "d",
        "Цена продажи": "100",
        "Остаток": "0",
        "Изображения": "",
        "Параметр: Тип": "",
        "Параметр: Тип товара": "",
        "Параметр: Бренд": "",
        "Параметр: Производитель": "",
        "ID товара": "1",
    }
    assert row_to_ad(row, FeedConfig(skip_zero_stock=True)) is None
    assert row_to_ad(row, FeedConfig(skip_zero_stock=False)) is not None


def test_convert_csv_limit_and_xml(tmp_path: Path):
    csv_path = _write_csv(
        tmp_path / "sample.csv",
        [
            '1;Микроскоп Test;;"<p>Desc1</p>";https://cdn.example/a.jpg;ART1;1000;2;Levenhuk;;Микроскоп;',
            '2;Фонарь Test;;"Desc2";https://cdn.example/b.jpg;ART2;200;1;beCamp;;Кемпинговый фонарь;',
            '3;Прочее;;"Desc3";;ART3;50;5;;;;',
        ],
    )
    ads = convert_csv(csv_path, FeedConfig(address="Адрес"), limit=2)
    assert len(ads) == 2
    assert ads[0].id == "ART1"
    assert ads[0].category == "Оборудование для бизнеса"
    assert ads[0].extra["GoodsSubType"] == "Микроскопы"
    assert ads[1].category == "Спорт и отдых"
    assert ads[1].extra["TourismType"] == "Фонари и\xa0лампы"

    xml = xml_to_string(ads)
    root = ET.fromstring(xml)
    assert root.tag == "Ads"
    assert root.attrib["formatVersion"] == "3"
    assert len(root.findall("Ad")) == 2
    first = root.find("Ad")
    assert first is not None
    assert first.findtext("Id") == "ART1"
    assert first.findtext("Category") == "Оборудование для бизнеса"
    assert first.findtext("GoodsType") == "Лабораторное"
    assert first.findtext("GoodsSubType") == "Микроскопы"
    assert first.findtext("Price") == "1000"
    assert first.findtext("Address") == "Адрес"
    images = first.find("Images")
    assert images is not None
    assert images.find("Image").attrib["url"] == "https://cdn.example/a.jpg"

    out = write_xml(ads, tmp_path / "feed.xml")
    assert out.exists()
    raw = out.read_text(encoding="utf-8")
    assert "formatVersion" in raw
    assert "<![CDATA[" in raw
    assert "<p>Артикул: ART1</p>" in raw
    assert "<p>Desc1</p>" in raw


def test_convert_rows_requires_id():
    with pytest.raises(ConversionError):
        convert_rows(
            [
                {
                    "Артикул": "",
                    "ID товара": "",
                    "Внешний ID": "",
                    "ID варианта": "",
                    "Название товара или услуги": "x",
                    "Цена продажи": "1",
                    "Описание": "d",
                }
            ]
        )
