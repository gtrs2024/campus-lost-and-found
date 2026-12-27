"""Browsing and searching."""

from datetime import timedelta

from django.utils import timezone

from .base import ItemTestCase


class SearchTests(ItemTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.make_item(
            cls.other, "Bunch of keys", category="keys", location="Sports hall",
            caption="Three keys on a 100% steel ring",
            found_on=timezone.localdate() - timedelta(days=10),
        )

    def search(self, **query):
        page = self.get(self.other, "item_list", **query).context["page"]
        return {item.title for item in page}

    def test_each_filter(self):
        umbrella, keys = {"Black umbrella"}, {"Bunch of keys"}
        week_ago = (timezone.localdate() - timedelta(days=7)).isoformat()
        for query, expected in (
            ({}, umbrella | keys),
            ({"q": "UMBRELLA"}, umbrella),
            ({"q": "wooden black"}, umbrella),  # every word, in any order
            ({"q": "wooden keys"}, set()),
            ({"q": "library"}, umbrella),
            ({"category": "keys"}, keys),
            ({"place": "sports"}, keys),
            ({"since": week_ago}, umbrella),
            ({"q": "ring", "category": "clothing"}, set()),
        ):
            with self.subTest(query=query):
                self.assertEqual(self.search(**query), expected)

    def test_sql_injection_does_nothing(self):
        for attack in ("' OR 1=1 --", "'; DROP TABLE items_item; --", "\\"):
            for box in ("q", "place"):
                with self.subTest(attack=attack, box=box):
                    self.assertEqual(self.search(**{box: attack}), set())
        self.assertEqual(len(self.search()), 2)

    def test_percent_sign_is_not_a_wildcard(self):
        self.assertEqual(self.search(q="%"), {"Bunch of keys"})

    def test_nonsense_input_does_not_crash_the_page(self):
        for query in (
            {"since": "not-a-date"}, {"category": "nope"}, {"page": "-5"}, {"page": "x"},
            {"q": "a\x00b"}, {"q": "x" * 5000},
        ):
            with self.subTest(query=str(query)[:40]):
                self.assertEqual(self.get(self.other, "item_list", **query).status_code, 200)

    def test_long_lists_are_split_into_pages_and_keep_the_search(self):
        for number in range(13):
            self.make_item(self.other, f"Pen {number}", category="books")
        response = self.get(self.other, "item_list", category="books")
        self.assertEqual(len(response.context["page"]), 12)
        self.assertContains(response, "?category=books&amp;page=2")
        self.assertEqual(self.search(category="books", page=2), {"Pen 0"})
