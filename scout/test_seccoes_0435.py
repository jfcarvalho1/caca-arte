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


class LivrosInfantis(unittest.TestCase):
    def test_exemplos_do_dono(self):
        g = "José de Guimarães"
        for title, full in (("Isto é que Foi Ser! Álvaro Magalhães", ""),
                            ("O circo maravilhoso da serpente vermelha", ""),
                            ("Umas Botas de Sete Léguas", ""),
                            ("A Nau Catrineta", "Romance popular ilustrado por José de Guimarães")):
            self.assertTrue(r.is_bd(ad(title, g), F, full), title)

    def test_edicao_de_outro_ilustrador(self):
        self.assertFalse(r.is_bd(ad("A Menina do Mar", "Noronha da Costa"), F, "Ilustrações de Fernanda Fragateiro"))
        self.assertTrue(r.is_bd(ad("A Menina do Mar", "Noronha da Costa"), F, "Ilustrações de Luís Noronha da Costa"))
        self.assertFalse(r.is_bd(ad("A Nau Catrineta", "José de Guimarães"), F, "Livro antigo"))

    def test_outros_titulos(self):
        self.assertTrue(r.is_bd(ad("O cão que comia a chuva - Richard Zimler", "Júlio Pomar"), F, ""))
        self.assertTrue(r.is_bd(ad("Álbum de família, Jorge Listopad", "José de Guimarães"), F, "com José de Guimarães"))
        self.assertFalse(r.is_bd(ad("Álbum de família antigo", "José de Guimarães"), F, "Fotografias"))

    def test_bloco_operatorio(self):
        self.assertTrue(r.is_bd(ad("Julio Resende ‘Bloco Operatorio’", "Júlio Resende"), F, "Junho 2000"))
        self.assertFalse(r.is_bd(ad("Enfermagem em Bloco Operatório", "Júlio Resende"), F, "Lidel"))

    def test_livro_infantil_ilustrado(self):
        self.assertTrue(r.is_bd(ad("Um livro qualquer", "Manuel Cargaleiro", "Livro infantil com ilustrações de Manuel Cargaleiro"), F))
        self.assertTrue(r.is_bd(ad("Amadeo de Souza-Cardoso - livro infantil sobre o pintor", "Amadeo de Souza-Cardoso"), F))

    def test_nao(self):
        self.assertFalse(r.is_bd(ad("A Selva", "Júlio Pomar", "Ilustrações de Júlio Pomar"), F))
        self.assertFalse(r.is_bd(ad("As Aventuras de Maria", "Vieira da Silva", "Colecção infanto-juvenil. Edições Vieira da Silva"), F))
        self.assertFalse(r.is_bd(ad("Paula Rego Nursery Rhymes etching", "Paula Rego"), F))
        self.assertFalse(r.is_bd(ad("Paula Rego Oratorio", "Paula Rego", "Pinturas de mulheres e crianças"), F))

    def test_nao_repete_nos_catalogos(self):
        it = ad("As Botas do Sargento, ilustrações de Paula Rego", "Paula Rego")
        r.mark_sections(it, F)
        self.assertEqual((it.get("bd"), it.get("cat")), (True, None))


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
            done = r.run_plan([("Júlio Pomar", "Júlio Pomar banda desenhada", "OLX")], r.time.time() + 60)
            self.assertEqual(r.run_plan([("a", "b", "OLX")], 0), [])
        rows = done[0][3]
        self.assertEqual((len(rows[0]["_full"]), len(rows[0]["description"])), (900, 400))
        self.assertEqual(before, (a.artist_in, a.make_item))

    def test_luis_liberato_seguido(self):
        self.assertIn("Luís Liberato", r.app.ARTISTS)


class FalsosResultados(unittest.TestCase):
    """Casos vistos na pesquisa real de 25-12-2026."""
    def test_cromos_de_basebol(self):
        for t, d in (("2023 Topps Chrome Luis Liberato RC Auto #RA-LL Padres", ""),
                     ("Luis Liberato 2023 Choice El Paso Chihuahuas #06", "Ungraded.")):
            self.assertTrue(r.is_homonym(ad(t, "Luís Liberato", d)), t)
        self.assertFalse(r.is_homonym(ad("Luis Liberato - Habitat XXVI", "Luís Liberato", "Acrílico sobre tela", "Arte")))
        self.assertFalse(r.is_homonym(ad("Serigrafia Luís Liberato", "Luís Liberato", "Assinada")))
        self.assertFalse(r.is_homonym(ad("Baseball", "Paula Rego")))

    def test_infantil_longe_do_artista(self):
        full = "Escreveu também literatura infantil. " + "x " * 300 + "Bichos, ilustrado por Júlio Pomar"
        self.assertFalse(r.is_bd(ad("A Caminhada", "Júlio Pomar"), F, full))

    def test_ilustracoes_de_outro_livro(self):
        full = "Poeta. Em 1950 publicou o livro infantil Bichos, Bichinhos e Bicharocos, com desenhos de Júlio Pomar"
        self.assertFalse(r.is_bd(ad("A Caminhada - Livro de Vivências", "Júlio Pomar"), F, full))
        self.assertTrue(r.is_bd(ad("Conto de Graça Moura, ilustrações de Paula Rego", "Paula Rego"), F,
                                "As Botas do Sargento, um conto ilustrado por Paula Rego"))

    def test_so_a_capa(self):
        self.assertFalse(r.is_bd(ad("Terra com Sede", "Júlio Pomar"), F, "Um conto. Capa ilustrada por Júlio Pomar"))
        self.assertTrue(r.is_bd(ad("Outro livro", "Júlio Pomar"), F, "Um conto. Ilustrado por Júlio Pomar"))

    def test_livros_confirmados(self):
        self.assertTrue(r.is_bd(ad("7889 O Grande Pintor de Conceição de Sousa Gomes", "Júlio Resende"), F, ""))
        self.assertTrue(r.is_bd(ad("Tesouros Poéticos da Literatura Portuguesa para Crianças", "Júlio Pomar"), F, "Ilustrações de Júlio Pomar"))


if __name__ == "__main__":
    unittest.main()
