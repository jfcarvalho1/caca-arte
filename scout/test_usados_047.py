import sys, unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from scout_engine import adapters as a

AM = HERE / "data" / "amostras"
fake = lambda name: (lambda url, timeout=None: (AM / name).read_bytes())


class UsadosInternacionais(unittest.TestCase):
    def test_kleinanzeigen(self):
        r = a.search_kleinanzeigen("Júlio Pomar", "Todas", 60, fake("kleinanzeigen_julio_pomar.html"), {}, 1)
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["price"], 500.0)
        self.assertTrue(r[0]["url"].startswith("https://www.kleinanzeigen.de/s-anzeige/"))

    def test_marktplaats_filtra_artista(self):
        r = a.search_marktplaats("Cruzeiro Seixas", "Todas", 60, fake("marktplaats_cruzeiro_seixas.json"), {})
        self.assertEqual([x["price"] for x in r], [70.0])
        self.assertIn("licitação", r[0]["availability"])

    def test_wallapop(self):
        r = a.search_wallapop("Cruzeiro Seixas", "Todas", 60, fake("wallapop_cruzeiro_seixas.json"), {})
        self.assertEqual(len(r), 3)
        self.assertTrue(all(x["url"].startswith("https://es.wallapop.com/item/") for x in r))
        self.assertIn("Portugal", r[0]["location"])

    def test_vinted(self):
        blk = ('<div data-testid="product-item-id-1--image"><img src="https://i/x.webp" alt="Eu Falo em Chamas, '
               'Cruzeiro Seixas, Estado: Muito bom, 7.50 €, 8.58 €"/></div><a href="/items/1-eu-falo?referrer=catalog"')
        r = a.search_vinted("Cruzeiro Seixas", "Todas", 60, lambda u, t=None: blk.encode(), {})
        self.assertEqual((r[0]["title"], r[0]["price"]), ("Eu Falo em Chamas, Cruzeiro Seixas", 7.5))


if __name__ == "__main__":
    unittest.main()
