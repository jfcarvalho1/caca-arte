import json, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scout_engine import adapters as a


def prod(i, name, price, stock=True):
    return {"name": name, "permalink": "https://ecolivros.pt/livro/%d/" % i, "is_in_stock": stock,
            "is_purchasable": True, "prices": {"price": str(price), "currency_minor_unit": 2},
            "images": [{"src": "https://ecolivros.pt/x%d.jpg" % i}], "short_description": "", "description": ""}


class Eco(unittest.TestCase):
    def test_catalogo(self):
        a._WOO_CATALOG.clear()
        pages = {1: [prod(i, "Livro %d" % i, 300) for i in range(100)],
                 2: [prod(200, "Poesia – Mário Cesariny", 1250), prod(201, "Outro – Mário Cesariny", 0),
                     prod(202, "Mário Cesariny – Pena Capital", 800, stock=False)]}
        calls = []
        def fetch(url, timeout=None, **k):
            calls.append(url)
            n = int(url.split("page=")[-1].split("&")[0])
            return json.dumps(pages.get(n, [])).encode()
        r = a.search_woo_catalog("Mário Cesariny", "Todas", 60, fetch, {}, "https://ecolivros.pt", "Ecolivros")
        self.assertEqual([x["price"] for x in r], [12.5])
        a.search_woo_catalog("Paula Rego", "Todas", 60, fetch, {}, "https://ecolivros.pt", "Ecolivros")
        self.assertEqual(len(calls), 2)  # catálogo descarregado só uma vez


if __name__ == "__main__":
    unittest.main()
