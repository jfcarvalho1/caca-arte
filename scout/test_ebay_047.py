import json, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scout_engine import adapters as a


class EbayAPI(unittest.TestCase):
    def test_pesquisa_por_mercados_e_preco_em_euros(self):
        calls = []

        def fetch(url, timeout=None, data=None, extra_headers=None):
            calls.append((url, (extra_headers or {}).get("X-EBAY-C-MARKETPLACE-ID")))
            if "oauth2" in url:
                return json.dumps({"access_token": "T", "expires_in": 7200}).encode()
            mk = extra_headers["X-EBAY-C-MARKETPLACE-ID"]
            items = [{"title": "Paula Rego etching signed", "itemId": "v1|1|0", "legacyItemId": "1",
                      "itemWebUrl": "https://www.ebay.de/itm/1?x=1", "price": {"value": "120.00", "currency": "EUR"},
                      "image": {"imageUrl": "https://i.ebayimg.com/1.jpg"}, "buyingOptions": ["FIXED_PRICE"],
                      "itemLocation": {"country": "DE"},
                      "shippingOptions": [{"shippingCost": {"value": "15.00", "currency": "EUR"}}]},
                     {"title": "Unrelated vase", "itemId": "v1|2|0", "itemWebUrl": "https://www.ebay.de/itm/2",
                      "price": {"value": "5", "currency": "EUR"}}]
            if mk == "EBAY_US" and "deliveryCountry" not in url:
                items = [{"title": "Paula Rego lithograph", "itemId": "v1|9|0", "legacyItemId": "9",
                          "itemWebUrl": "https://www.ebay.com/itm/9", "price": {"value": "50", "currency": "USD"}}]
            elif mk == "EBAY_US":
                items = []
            elif mk in ("EBAY_ES", "EBAY_IT", "EBAY_IE", "EBAY_NL", "EBAY_PL", "EBAY_CA", "EBAY_AU"):
                items = items[:1] if mk == "EBAY_ES" else []
            if mk == "EBAY_GB":
                items = [{"title": "Paula Rego print", "itemId": "v1|3|0", "legacyItemId": "3",
                          "itemWebUrl": "https://www.ebay.co.uk/itm/3", "price": {"value": "80", "currency": "GBP"},
                          "buyingOptions": ["AUCTION"]}]
            return json.dumps({"itemSummaries": items}).encode()

        a._EBAY_TOKEN.clear()
        r = a.search_ebay("Paula Rego", "Todas", 60, fetch, {}, "APP", "CERT")
        self.assertEqual(len(r), 3)
        self.assertIn("perguntar ao vendedor", r[2]["shipping"])
        self.assertIn("15.00", r[0]["shipping"])
        self.assertEqual(r[0]["price"], 120.0)
        self.assertEqual(r[0]["url"], "https://www.ebay.de/itm/1")
        self.assertIsNone(r[1]["price"])
        self.assertIn("GBP", r[1]["description"])
        self.assertIn("Leilão", r[1]["availability"])
        self.assertEqual(len([c for c in calls if c[1]]), 2 * len(a.EBAY_MARKETPLACES))
        self.assertFalse(any(m in ("EBAY_DE", "EBAY_FR", "EBAY_BE", "EBAY_AT", "EBAY_CH") for _, m in calls))

    def test_acentos_e_livros(self):
        qs = []

        def fetch(url, timeout=None, data=None, extra_headers=None):
            if "oauth2" in url:
                return json.dumps({"access_token": "T", "expires_in": 7200}).encode()
            qs.append(url)
            items = [{"title": "Jose DE GUIMARAES serigrafia signed", "itemId": "a", "legacyItemId": "a",
                      "itemWebUrl": "https://www.ebay.fr/itm/a", "price": {"value": "440", "currency": "EUR"},
                      "categories": [{"categoryName": "Art"}]},
                     {"title": "José de Guimarães catálogo Afrontamento", "itemId": "b", "legacyItemId": "b",
                      "itemWebUrl": "https://www.ebay.es/itm/b", "price": {"value": "30", "currency": "EUR"},
                      "categories": [{"categoryName": "Libros, revistas y cómics"}]}]
            return json.dumps({"itemSummaries": items}).encode()

        a._EBAY_TOKEN.clear()
        r = a.search_ebay("José de Guimarães", "Todas", 60, fetch, {}, "APP", "CERT")
        self.assertEqual(len(r), 2)
        self.assertTrue(any("Jose%20De%20Guimaraes" in u for u in qs))
        a._EBAY_TOKEN.clear()
        r = a.search_ebay("José de Guimarães", "Todas", 60, fetch, {}, "APP", "CERT", books=True)
        self.assertEqual([x["listing_id"] for x in r], ["b"])

    def test_sem_chaves_falha_com_mensagem(self):
        with self.assertRaises(RuntimeError):
            a.search_ebay("Paula Rego", "Todas", 60, None, {}, "", "")


if __name__ == "__main__":
    unittest.main()
