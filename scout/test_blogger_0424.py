import json, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scout_engine import adapters as a

FEED = {"feed": {"entry": [
    {"title": {"$t": "Livro Correspondências Vieira da Silva por Mário Cesariny"},
     "content": {"$t": "<p>Autor: Mário Cesariny</p><p>Editora: Assírio &amp; Alvim</p><p>Preço: 39,99€</p>"},
     "link": [{"rel": "alternate", "href": "https://euandoaler.blogspot.com/2020/09/x.html"}],
     "media$thumbnail": {"url": "https://blogger.googleusercontent.com/img/b/abc/s72-c/capa.jpg"},
     "published": {"$t": "2026-08-12T10:00:00Z"}},
    {"title": {"$t": "Jornal de Letras"}, "content": {"$t": "Nove contos. 7,99€"},
     "link": [{"rel": "alternate", "href": "https://euandoaler.blogspot.com/2026/09/j.html"}]},
    {"title": {"$t": "Livro Cesariny VENDIDO"}, "content": {"$t": "Mário Cesariny 20,00€"},
     "link": [{"rel": "alternate", "href": "https://euandoaler.blogspot.com/2026/09/v.html"}]},
    {"title": {"$t": "Livro Pena Capital"}, "content": {"$t": "Autor: Mário Cesariny. " + "Muito ilustrado. " * 30 + "INDISPONÍVEL"},
     "link": [{"rel": "alternate", "href": "https://euandoaler.blogspot.com/2026/09/i.html"}]},
    {"title": {"$t": "#Livro Corpo Visível"}, "content": {"$t": "Autor: Mário Cesariny. Para ser notificado(a) quando estiver disponível clique AQUI"},
     "link": [{"rel": "alternate", "href": "https://euandoaler.blogspot.com/2026/09/n.html"}]},
    {"title": {"$t": "Livros avulso"}, "content": {"$t": "INDISPONÍVEL: vol. 1. Mário Cesariny, vol. 2: 9,99€"},
     "link": [{"rel": "alternate", "href": "https://euandoaler.blogspot.com/2026/09/a.html"}]},
]}}


class Blogger(unittest.TestCase):
    def test_feed(self):
        urls = []
        def fetch(url, timeout=None, **k):
            urls.append(url)
            return json.dumps(FEED).encode()
        r = a.search_blogger_shop("Mário Cesariny", "Todas", 60, fetch, {}, "https://euandoaler.blogspot.com", "Eu Ando A Ler")
        self.assertEqual([x["price"] for x in r], [39.99, 9.99])
        self.assertEqual(r[0]["price"], 39.99)
        self.assertIn("/s600/", r[0]["image"])
        self.assertIn("feeds/posts/default?alt=json", urls[0])


if __name__ == "__main__":
    unittest.main()
