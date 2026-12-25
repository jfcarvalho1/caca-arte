import sys, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent))
import scout_runner as r

F = set(r.app.ARTISTS)


def ad(title, artist, desc="", area="Usados"):
    return {"title": title, "artist": artist, "description": desc, "area": area}


class BandaDesenhada(unittest.TestCase):
    def test_sim(self):
        self.assertTrue(r.is_bd(ad("Banda desenhada de Júlio Resende", "Júlio Resende"), F))
        self.assertTrue(r.is_bd(ad("Matulão e Matulinho", "Júlio Resende"), F))
        self.assertTrue(r.is_bd(ad("Livro Três Histórias Desenhadas de Almada Negreiros", "Almada Negreiros"), F))
        self.assertTrue(r.is_bd(ad("Revista antiga", "Júlio Pomar", "Álbum de BD com desenhos de Júlio Pomar e outros"), F))
        self.assertTrue(r.is_bd(ad("Álbum colectivo de BD", "José de Guimarães", "x " * 400 + "José de Guimarães"), F))

    def test_nao(self):
        # Local da exposição, não o artista
        self.assertFalse(r.is_bd(ad("0 Figura. Homenagem a José Garcês", "Artur Bual",
            "Galeria Municipal Artur Bual. FIBDA (Festival Internacional de Banda Desenhada da Amadora).", "Livros"), F))
        self.assertFalse(r.is_bd(ad("Banda desenhada Júlio Verne", "Júlio Pomar"), F))
        self.assertFalse(r.is_bd(ad("Serigrafia Júlio Pomar", "Júlio Pomar", "Assinada."), F))
        self.assertFalse(r.is_bd(ad("Lote", "Júlio Pomar", "Júlio Pomar. " + "x " * 200 + "banda desenhada"), F))
        self.assertFalse(r.is_bd(ad("Vieira da Silva Werkverzeichnis Bd. 2", "Vieira da Silva"), F))
        self.assertFalse(r.is_bd(ad("BD Tintin", "Vários / outros"), F))


class Catalogos(unittest.TestCase):
    def test_sim(self):
        for t, a in (("Catálogo Ode Marítima de José de Guimarães 1995", "José de Guimarães"),
                     ("Cartaz 25 Abril, Vieira da Silva", "Vieira da Silva"),
                     ("Invitación a exposición PAULA REGO", "Paula Rego"),
                     ("O Burro-em-Pé, ilustrações de Júlio Pomar", "Júlio Pomar")):
            self.assertTrue(r.is_catalogo(ad(t, a), F), t)

    def test_nao(self):
        self.assertFalse(r.is_catalogo(ad("Serigrafia Paula Rego assinada", "Paula Rego"), F))
        self.assertFalse(r.is_catalogo(ad("Camiseta Amadeo de Souza Cardoso Exposición", "Amadeo de Souza-Cardoso"), F))
        self.assertFalse(r.is_catalogo(ad("Catálogo Malangatana", "Artur Bual", "Galeria Municipal Artur Bual"), F))
        self.assertFalse(r.is_catalogo(ad("Catálogo Paula Rego", "Paula Rego", area="Livros"), F))


class Pesquisa(unittest.TestCase):
    def test_search_open_repoe_filtros_e_traz_descricao_completa(self):
        from scout_engine import adapters as a
        before = a.artist_in, a.make_item

        def fake(source, query, category, limit, warnings):
            self.assertTrue(a.artist_in("qualquer", "coisa"))
            return [a.make_item(query, source, "Álbum", "https://x.pt/1", None, "", "y" * 900)]
        with mock.patch.object(r.app, "search_one", fake):
            rows = r.search_open("OLX", "Júlio Pomar banda desenhada")
        self.assertEqual((len(rows[0]["_full"]), len(rows[0]["description"])), (900, 400))
        self.assertEqual(before, (a.artist_in, a.make_item))

    def test_luis_liberato_seguido(self):
        self.assertIn("Luís Liberato", r.app.ARTISTS)


if __name__ == "__main__":
    unittest.main()
