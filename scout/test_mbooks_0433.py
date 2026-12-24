import json, sys, unittest
from pathlib import Path
from urllib.parse import unquote
sys.path.insert(0, str(Path(__file__).resolve().parent))
import Caca_Arte_Scout as app
import scout_runner


def product(name, price, stock=True, desc=""):
    return {"name": name, "permalink": "https://mbooks.pt/produto/x-%s/" % price, "description": desc,
            "short_description": "", "is_in_stock": stock, "images": [{"src": "https://mbooks.pt/a.jpg"}],
            "prices": {"price": price, "currency_minor_unit": 2}}


class T(unittest.TestCase):
    def setUp(self):
        self.get, self.urls = app.get, []

    def tearDown(self):
        app.get = self.get

    def test_livros(self):
        def fake(url, *a, **k):
            self.urls.append(unquote(url))
            return json.dumps([product("J&#250;lio Pomar &#8211; Cat&#225;logo", "550"),
                               product("Júlio Pomar esgotado no armazém", "700", stock=False),
                               product("Pintura a Aguarela", "500")]).encode()
        app.get = fake
        rows = app.search_one("Mbooks", "Júlio Pomar", "Todas", 60, [])
        self.assertEqual([(r["title"], r["price"], r["source"]) for r in rows], [("Júlio Pomar – Catálogo", 5.5, "Mbooks")])
        self.assertTrue(self.urls[0].startswith("https://mbooks.pt/wp-json/wc/store/v1/products?search=Júlio Pomar"))

    def test_so_em_livros(self):
        self.assertEqual([a for a, s in scout_runner.AREAS.items() if "Mbooks" in s], ["Livros"])


if __name__ == "__main__":
    unittest.main()
