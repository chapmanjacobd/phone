#!/usr/bin/env pytest

import os


def test_build_search_url_quotes_query_for_each_store(load_script):
    grocery_compare = load_script("grocery.compare", "grocery_compare")
    query = "organic milk 2%"

    assert grocery_compare.build_search_url(
        grocery_compare.STORES["walmart"], query
    ) == ("https://www.walmart.com/search?q=organic+milk+2%25")
    assert grocery_compare.build_search_url(
        grocery_compare.STORES["target"], query
    ) == ("https://www.target.com/s?searchTerm=organic+milk+2%25")


def test_parse_price_returns_numeric_value_from_product_text(load_script):
    grocery_compare = load_script("grocery.compare", "grocery_compare")

    assert grocery_compare.parse_price("$4.99 each or 2 for $8") == 4.99
    assert grocery_compare.parse_price("See price in cart") is None


def test_sort_products_puts_unpriced_items_last(load_script):
    grocery_compare = load_script("grocery.compare", "grocery_compare")
    products = [
        {"title": "Unavailable", "price": None, "quantity": None, "unit": ""},
        {"title": "Small milk", "price": 2.50, "quantity": 32, "unit": "fl oz"},
        {"title": "Large milk", "price": 4.00, "quantity": 64, "unit": "fl oz"},
    ]

    assert grocery_compare.sort_products(products) == [
        {"title": "Large milk", "price": 4.00, "quantity": 64, "unit": "fl oz"},
        {"title": "Small milk", "price": 2.50, "quantity": 32, "unit": "fl oz"},
        {"title": "Unavailable", "price": None, "quantity": None, "unit": ""},
    ]


def test_detect_quantity_normalizes_common_units(load_script):
    grocery_compare = load_script("grocery.compare", "grocery_compare")

    assert grocery_compare.detect_quantity("Store Milk, 64 fl oz") == {
        "quantity": 64.0,
        "unit": "fl oz",
        "normalized_quantity": 64.0,
    }
    assert grocery_compare.detect_quantity("Large Eggs, 12 ct") == {
        "quantity": 12.0,
        "unit": "ct",
        "normalized_quantity": 12.0,
    }


def test_clean_products_normalizes_price_and_comparison_fields(load_script):
    grocery_compare = load_script("grocery.compare", "grocery_compare")

    products = grocery_compare.clean_products(
        [
            {
                "title": "  Store Milk, 64 fl oz  ",
                "priceText": "$3.08",
                "url": "https://example.test/milk",
            }
        ],
        max_results=10,
    )

    assert products == [
        {
            "title": "Store Milk, 64 fl oz",
            "price": 3.08,
            "price_text": "$3.08",
            "quantity": 64.0,
            "unit": "fl oz",
            "url": "https://example.test/milk",
            "comparison_key": "store milk 64 fl oz",
        }
    ]


def test_terminal_link_uses_url_as_click_target_and_short_label(load_script):
    grocery_compare = load_script("grocery.compare", "grocery_compare")

    link = grocery_compare.terminal_link("URL", "https://example.test/product")

    assert "https://example.test/product" in link
    assert "URL" in link
    if os.environ.get("TMUX"):
        assert link.startswith("\x1bPtmux;\x1b\x1b]")
        assert link.endswith("\x1b\\")
    else:
        assert link == ("\x1b]8;;https://example.test/product\x1b\\URL\x1b]8;;\x1b\\")


def test_jewel_api_request_is_store_scoped(load_script):
    grocery_compare = load_script("grocery.compare", "grocery_compare")

    params = grocery_compare.jewel_api_params("whole milk", "4500", 10)

    assert params["storeid"] == "4500"
    assert params["q"] == "whole milk"
    assert params["channel"] == "pickup"


def test_jewel_api_products_extract_nested_price_and_url(load_script):
    grocery_compare = load_script("grocery.compare", "grocery_compare")

    products = grocery_compare.jewel_api_products(
        {
            "response": {
                "entities": [
                    {
                        "productName": "Store Milk, 64 fl oz",
                        "price": {"regularPrice": 3.08},
                        "productUrl": "/shop/product-details.123.html",
                    }
                ]
            }
        },
        "https://www.jewelosco.com/shop/search-results.html?searchTerm=milk",
    )

    assert products == [
        {
            "title": "Store Milk, 64 fl oz",
            "priceText": "$3.08",
            "url": "https://www.jewelosco.com/shop/product-details.123.html",
            "raw": (
                '{"productName": "Store Milk, 64 fl oz", "price": '
                '{"regularPrice": 3.08}, "productUrl": '
                '"/shop/product-details.123.html"}'
            ),
        }
    ]
