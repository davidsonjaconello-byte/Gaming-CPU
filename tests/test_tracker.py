import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cpu_tracker as t  # noqa: E402


def offer(id, title, price, state="used", negotiable=False, currency="PLN", city="Kraków"):
    """Build an offer in the same shape the OLX.pl /api/v1/offers endpoint returns."""
    params = [{"key": "state", "name": "Stan", "type": "select",
               "value": {"key": state, "label": "Używane" if state == "used" else "Nowe"}}]
    if price is not None:
        params.insert(0, {"key": "price", "name": "Cena", "type": "price",
                          "value": {"value": price, "type": "price", "negotiable": negotiable,
                                    "currency": currency, "label": f"{price} zł"}})
    return {
        "id": id, "url": f"https://www.olx.pl/d/oferta/cpu-{id}.html", "title": title,
        "created_time": "2026-11-20T10:00:00+01:00", "business": False, "params": params,
        "location": {"city": {"name": city}, "region": {"name": "Małopolskie"}},
        "delivery": {"rock": {"active": True}},
    }


def page(offers, has_next=False):
    links = {"self": {"href": "x"}}
    if has_next:
        links["next"] = {"href": "y"}
    return {"data": offers, "metadata": {"total_elements": len(offers)}, "links": links}


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.cfg = t.load_config()
        self.cfg["request_delay_seconds"] = 0
        self.cpu = self.cfg["cpus"][0]  # 5800X3D

    def test_parse_offer(self):
        l = t.parse_offer(offer(1, "Ryzen 7 5800X3D", 1150, negotiable=True), self.cpu["name"])
        self.assertEqual((l.id, l.price, l.condition, l.city, l.olx_delivery), ("1", 1150.0, "used", "Kraków", True))
        self.assertEqual(l.price_label(), "1 150 zł (do negocjacji)")

    def test_relevance_filter(self):
        def ok(title, price=1100, **kw):
            return t.is_relevant(t.parse_offer(offer(1, title, price, **kw), self.cpu["name"]), self.cpu, self.cfg)

        self.assertTrue(ok("AMD Ryzen 7 5800X3D BOX gwarancja"))
        self.assertTrue(ok("ryzen 5800 x3d"))
        self.assertTrue(ok("Procesor R7 5800-X3D"))
        self.assertFalse(ok("Kupię Ryzen 5800X3D"))              # wanted ad
        self.assertFalse(ok("Zestaw 5800X3D + płyta B550"))       # bundle
        self.assertFalse(ok("Ryzen 7 5800X"))                     # wrong CPU
        self.assertFalse(ok("Ryzen 7 5700X3D"))                   # different tracked CPU
        self.assertFalse(ok("5800X3D", price=50))                 # junk price
        self.assertFalse(ok("5800X3D", price=None))               # no price / exchange
        self.assertFalse(ok("5800X3D", currency="EUR"))

    def test_condition_filter(self):
        self.cfg["condition"] = "new"
        used = t.parse_offer(offer(1, "5800X3D", 1100, state="used"), self.cpu["name"])
        new = t.parse_offer(offer(2, "5800X3D", 1300, state="new"), self.cpu["name"])
        self.assertFalse(t.is_relevant(used, self.cpu, self.cfg))
        self.assertTrue(t.is_relevant(new, self.cpu, self.cfg))

    def test_search_paginates_and_dedupes(self):
        full = [offer(i, f"Ryzen 5800X3D #{i}", 1000 + i) for i in range(t.PAGE_SIZE)]
        pages = [page(full, has_next=True), page([offer(0, "Ryzen 5800X3D #0", 1000), offer(999, "5800X3D", 900)])]
        calls = []

        def fake_fetch(url):
            calls.append(url)
            return pages[len(calls) - 1]

        result = t.search_cpu(self.cpu, self.cfg, fake_fetch)
        self.assertEqual(len(calls), 2)
        self.assertIn("offset=50", calls[1])
        self.assertEqual(len(result), t.PAGE_SIZE + 1)
        self.assertEqual(result[0].price, 900)  # sorted cheapest first

    def test_state_new_drop_and_gone(self):
        name = self.cpu["name"]
        L = lambda i, p: t.parse_offer(offer(i, "5800X3D", p), name)  # noqa: E731
        state = {"listings": {}}

        # First run: everything is recorded but nothing is reported as new.
        self.assertEqual(t.update_state(state, [L(1, 1200), L(2, 1300)], "d1"), [])

        # Second run: listing 1 dropped in price, 2 disappeared, 3 is new.
        changes = t.update_state(state, [L(1, 1050), L(3, 999)], "d2")
        kinds = {(c.kind, c.listing.id) for c in changes}
        self.assertEqual(kinds, {("drop", "1"), ("new", "3")})
        drop = next(c for c in changes if c.kind == "drop")
        self.assertEqual(drop.old_price, 1200)
        self.assertFalse(state["listings"]["2"]["active"])
        self.assertEqual(state["listings"]["1"]["lowest_price"], 1050)

        # A failed search for this CPU must not mark its listings as gone.
        t.update_state(state, [], "d3", searched_cpus=set())
        self.assertTrue(state["listings"]["1"]["active"])

    def test_notify_target_filter(self):
        name = self.cpu["name"]
        targets = {name: 1100}
        cheap = t.Change("new", t.parse_offer(offer(1, "5800X3D", 1000), name))
        pricey = t.Change("new", t.parse_offer(offer(2, "5800X3D", 1500), name))
        ncfg = {"only_at_or_below_target": True}
        self.assertTrue(t.should_notify(cheap, targets, ncfg))
        self.assertFalse(t.should_notify(pricey, targets, ncfg))
        self.assertIn("DEAL", t.describe(cheap, targets))

    def test_run_once_end_to_end(self):
        responses = {
            "5800x3d": page([offer(1, "AMD Ryzen 7 5800X3D", 1199), offer(2, "Kupię 5800X3D", 900)]),
            "5700x3d": page([offer(3, "Ryzen 7 5700X3D nowy", 789, state="new", city="Warszawa")]),
        }

        def fake_fetch(url):
            for q, resp in responses.items():
                if f"query={q}" in url:
                    return resp
            raise OSError("OLX unreachable")  # 5600X3D search fails

        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(t, "STATE_PATH", Path(d) / "s.json"), \
                mock.patch.object(t, "HISTORY_PATH", Path(d) / "h.csv"), \
                mock.patch.object(t, "REPORT_PATH", Path(d) / "r.html"), \
                mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            result = t.run_once(self.cfg, fake_fetch)
            self.assertEqual(sorted(l.id for l in result.listings), ["1", "3"])
            self.assertEqual(len(result.errors), 1)
            report = (Path(d) / "r.html").read_text(encoding="utf-8")
            self.assertIn("1 199 zł", report)
            self.assertIn("deal", report)  # 5700X3D at 789 is below its 800 target
            self.assertEqual(len((Path(d) / "h.csv").read_text(encoding="utf-8").splitlines()), 3)


if __name__ == "__main__":
    unittest.main()
