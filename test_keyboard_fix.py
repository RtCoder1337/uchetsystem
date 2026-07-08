#!/usr/bin/env python3
"""
Test script to verify keyboard row limit fixes.
"""
import sys
import json
sys.path.insert(0, 'c:/Users/Admin/Desktop/vkbotsmena')

from botapp.vk_keyboard import VKKeyboard, build_paginated_keyboard, ITEMS_PER_PAGE, MAX_KEYBOARD_ROWS

def test_keyboard_row_limit():
    """Test that keyboard enforces row limit."""
    print("Testing keyboard row limit...")
    kb = VKKeyboard()
    
    # Try to add more than MAX_KEYBOARD_ROWS buttons
    for i in range(MAX_KEYBOARD_ROWS + 5):
        kb.add_callback_button(f"Button {i}", {"cmd": f"btn_{i}"})
    
    # Check that max rows were not exceeded
    assert kb.row_count <= MAX_KEYBOARD_ROWS, f"Keyboard has {kb.row_count} rows, max is {MAX_KEYBOARD_ROWS}"
    print(f"✓ Keyboard limited to {kb.row_count} rows (max: {MAX_KEYBOARD_ROWS})")

def test_pagination():
    """Test pagination with many items."""
    print("\nTesting pagination...")
    items = [{"id": i, "name": f"Item {i}"} for i in range(20)]
    
    def item_to_button(item):
        return {
            "text": f"Item {item['id']}",
            "payload": {"cmd": "select", "id": item['id']},
            "color": "primary"
        }
    
    # Test first page
    page_label, total_pages, kb = build_paginated_keyboard(
        items=items,
        item_to_button=item_to_button,
        base_payload={"cmd": "list_items"},
        current_page=0,
    )
    
    rows = len(kb.get("buttons", []))
    print(f"✓ Page 1: {rows} rows, {total_pages} total pages")
    assert rows <= MAX_KEYBOARD_ROWS, f"Keyboard has {rows} rows, max is {MAX_KEYBOARD_ROWS}"
    assert total_pages == 4, f"Expected 4 pages, got {total_pages}"
    
    # Test second page
    page_label2, total_pages2, kb2 = build_paginated_keyboard(
        items=items,
        item_to_button=item_to_button,
        base_payload={"cmd": "list_items"},
        current_page=1,
    )
    
    rows2 = len(kb2.get("buttons", []))
    print(f"✓ Page 2: {rows2} rows")
    assert rows2 <= MAX_KEYBOARD_ROWS

def test_supervisor_cities_menu():
    """Test supervisor cities menu with limit."""
    print("\nTesting supervisor cities menu...")
    from botapp.handlers.navigation import build_supervisor_cities_menu
    
    # Create mock cities data
    class MockCity:
        def __init__(self, id, name):
            self.id = id
            self.name = name
    
    cities = [(MockCity(i, f"City {i}"), []) for i in range(10)]
    kb = build_supervisor_cities_menu(cities)
    
    rows = kb.row_count
    print(f"✓ Cities menu: {rows} rows (should be ≤ {ITEMS_PER_PAGE - 3} items + 3 nav buttons)")
    assert rows <= MAX_KEYBOARD_ROWS, f"Keyboard has {rows} rows, max is {MAX_KEYBOARD_ROWS}"

def test_supervisor_points_menu():
    """Test supervisor points menu with limit."""
    print("\nTesting supervisor points menu...")
    from botapp.handlers.navigation import build_supervisor_points_menu
    
    class MockPoint:
        def __init__(self, id, name):
            self.id = id
            self.name = name
    
    class MockCity:
        def __init__(self, id):
            self.id = id
    
    points = [MockPoint(i, f"Point {i}") for i in range(20)]
    cities_data = [(MockCity(1), points)]
    kb = build_supervisor_points_menu(cities_data, 1)
    
    rows = kb.row_count
    print(f"✓ Points menu: {rows} rows (should be ≤ {ITEMS_PER_PAGE - 3} items + 2 nav buttons)")
    assert rows <= MAX_KEYBOARD_ROWS, f"Keyboard has {rows} rows, max is {MAX_KEYBOARD_ROWS}"

if __name__ == "__main__":
    print("="*60)
    print("VK Keyboard Row Limit Fix - Test Suite")
    print("="*60)
    
    try:
        test_keyboard_row_limit()
        test_pagination()
        test_supervisor_cities_menu()
        test_supervisor_points_menu()
        
        print("\n" + "="*60)
        print("✅ All tests passed!")
        print("="*60)
        print(f"\nConfiguration:")
        print(f"  MAX_KEYBOARD_ROWS: {MAX_KEYBOARD_ROWS}")
        print(f"  ITEMS_PER_PAGE: {ITEMS_PER_PAGE}")
        
    except AssertionError as e:
        print(f"\n❌ Test failed: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)