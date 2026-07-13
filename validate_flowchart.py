"""
Скрипт проверки файла bot_roles_flowchart.drawio.
Валидирует XML, структуру, экранирование HTML-тегов, ссылки на ячейки.
"""
import sys
import re
from xml.etree import ElementTree as ET

FILE = "bot_roles_flowchart.drawio"

# Ожидаемые вкладки и их минимальные ячейки
EXPECTED_DIAGRAMS = {
    "👑 Администратор": {
        "diagram_id": "page_admin",
        "required_cells": [
            "adm_start",  # главное меню
            "adm_u1",     # раздел Пользователи
            "adm_u2",     # раздел Точки продаж
            "adm_u3",     # раздел Назначения
            "adm_u4",     # раздел Отчёты
        ],
        "min_actions": 10,  # минимум кнопок-действий
    },
    "🔍 Супервайзер": {
        "diagram_id": "page_supervisor",
        "required_cells": [
            "sup_start",
            "sup_u1",  # Точки
            "sup_u2",  # Пользователи
            "sup_u3",  # Добавить продавца
            "sup_u4",  # Отчёты
        ],
        "min_actions": 8,
    },
    "🛒 Продавец": {
        "diagram_id": "page_seller",
        "required_cells": [
            "sel_reg",       # старт
            "sel_active_check",  # проверка активности
            "sel_start",     # главное меню
            "sel_check",     # есть открытая смена?
            "sel_open",      # открыть смену
            "sel_close",     # закрыть смену
        ],
        "min_actions": 6,
    },
    "📋 Общая схема": {
        "diagram_id": "page_overview",
        "required_cells": [
            "ov_admin",
            "ov_sup",
            "ov_sel",
            "ov_c1",
        ],
        "min_actions": 1,
    },
}

# ---------------------------------------------------------------------------
def check_xml_valid(path: str) -> bool:
    """Проверяет, что файл — валидный XML."""
    print("=" * 60)
    print("1. ПРОВЕРКА XML-ВАЛИДНОСТИ")
    try:
        tree = ET.parse(path)
        root = tree.getroot()
        print(f"   ✅ XML валиден. Корневой элемент: <{root.tag}>")
        return True
    except ET.ParseError as e:
        print(f"   ❌ Ошибка XML: {e}")
        return False

# ---------------------------------------------------------------------------
def check_html_escaping(path: str) -> bool:
    """Проверяет, что внутри value=\"...\" нет неэкранированных < >."""
    print("\n" + "=" * 60)
    print("2. ПРОВЕРКА ЭКРАНИРОВАНИЯ HTML-ТЕГОВ")
    with open(path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    bad_lines = []
    for i, line in enumerate(lines, 1):
        # Ищем value="..."
        m = re.search(r'value="([^"]*)"', line)
        if not m:
            continue
        val = m.group(1)
        # Убираем уже экранированные < > &
        cleaned = val.replace("<", "").replace(">", "").replace("&", "")
        if "<" in cleaned or ">" in cleaned:
            bad_lines.append((i, line.strip()[:120]))

    if bad_lines:
        print(f"   ❌ Найдено {len(bad_lines)} строк(и) с неэкранированными HTML-тегами:")
        for num, text in bad_lines:
            print(f"      Строка {num}: {text}")
        return False
    else:
        print("   ✅ Все HTML-теги экранированы (<...>)")
        return True

# ---------------------------------------------------------------------------
def check_diagrams(path: str) -> bool:
    """Проверяет наличие всех нужных вкладок (diagram) и их содержимое."""
    print("\n" + "=" * 60)
    print("3. ПРОВЕРКА ВКЛАДОК (DIAGRAMS)")
    tree = ET.parse(path)
    root = tree.getroot()

    diagrams = root.findall("diagram")
    found_names = {d.get("name", ""): d for d in diagrams}
    print(f"   Всего вкладок: {len(diagrams)}")

    all_ok = True
    for exp_name, exp_info in EXPECTED_DIAGRAMS.items():
        if exp_name in found_names:
            print(f"   ✅ Найдена: '{exp_name}'")
        else:
            print(f"   ❌ ОТСУТСТВУЕТ: '{exp_name}'")
            all_ok = False

    return all_ok

# ---------------------------------------------------------------------------
def check_cells_and_edges(path: str) -> bool:
    """Проверяет:
       - наличие обязательных ячеек в каждой вкладке
       - что все source/target рёбер ссылаются на существующие mxCell id
       - минимальное количество элементов (cell + edge)
    """
    print("\n" + "=" * 60)
    print("4. ПРОВЕРКА ЯЧЕЕК И РЁБЕР")
    tree = ET.parse(path)
    root = tree.getroot()

    all_ok = True

    for exp_name, exp_info in EXPECTED_DIAGRAMS.items():
        diag_id = exp_info["diagram_id"]
        diag = root.find(f".//diagram[@id='{diag_id}']")
        if diag is None:
            continue

        # Собираем все id ячеек (mxCell) внутри этой диаграммы
        cell_ids = set()
        edges = []
        for cell in diag.iter("mxCell"):
            cid = cell.get("id")
            if cid:
                cell_ids.add(cid)
            if cell.get("edge") == "1":
                edges.append(cell)

        # Проверка обязательных ячеек
        required = exp_info.get("required_cells", [])
        missing = [c for c in required if c not in cell_ids]
        if missing:
            print(f"   ❌ [{exp_name}] Отсутствуют ячейки: {missing}")
            all_ok = False
        else:
            print(f"   ✅ [{exp_name}] Все обязательные ячейки на месте")

        # Проверка ссылок рёбер
        broken_edges = []
        for edge in edges:
            src = edge.get("source")
            tgt = edge.get("target")
            eid = edge.get("id", "?")
            if src and src not in cell_ids:
                broken_edges.append(f"edge {eid}: source='{src}' не найден")
            if tgt and tgt not in cell_ids:
                broken_edges.append(f"edge {eid}: target='{tgt}' не найден")
        if broken_edges:
            print(f"   ❌ [{exp_name}] Битые ссылки в рёбрах:")
            for be in broken_edges:
                print(f"      {be}")
            all_ok = False

        # Минимальное количество
        min_act = exp_info.get("min_actions", 0)
        total = len(cell_ids)
        if total < min_act + 3:  # +3 на 0, 1 и легенду
            print(f"   ⚠️  [{exp_name}] Всего {total} ячеек (ожидается >= {min_act + 3})")

    return all_ok

# ---------------------------------------------------------------------------
def check_summary(path: str) -> dict:
    """Статистика по файлу."""
    tree = ET.parse(path)
    root = tree.getroot()

    stats = {}
    for diag in root.findall("diagram"):
        name = diag.get("name", "?")
        cells = list(diag.iter("mxCell"))  # noqa
        edges = sum(1 for c in cells if c.get("edge") == "1")
        vertices = len(cells) - edges
        stats[name] = {"vertices": vertices, "edges": edges}

    return stats

# ---------------------------------------------------------------------------
def main():
    print(f"🔍 Валидация файла: {FILE}\n")

    ok = True

    # 1. XML
    if not check_xml_valid(FILE):
        ok = False

    # 2. HTML escaping
    if not check_html_escaping(FILE):
        ok = False

    # 3. Diagrams
    if not check_diagrams(FILE):
        ok = False

    # 4. Cells & edges
    if not check_cells_and_edges(FILE):
        ok = False

    # 5. Статистика
    print("\n" + "=" * 60)
    print("5. СТАТИСТИКА ПО ВКЛАДКАМ")
    stats = check_summary(FILE)
    for name, s in stats.items():
        print(f"   📄 {name}: вершин={s['vertices']}, рёбер={s['edges']}")

    # Итог
    print("\n" + "=" * 60)
    if ok:
        print("🎉 ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ! Файл корректен.")
    else:
        print("⚠️  Есть проблемы, см. выше.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())