import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scout_engine import adapters as a

CERTOS = [
    ("José de Guimarães", "Guimarães, José de"),
    ("José de Guimarães", "Guimarâes, José de; Ribeiro, Ana Isabel; Ferr..."),
    ("José de Guimarães", "José de Guimarães"),
    ("Almada Negreiros", "Negreiros, José de Almada"),
    ("Almada Negreiros", "Negreiros, Almada"),
    ("Vieira da Silva", "Vieira da Silva, Maria Helena"),
    ("Cruzeiro Seixas", "Reis-Sá, Jorge; Seixas, Artur Cruzeiro (Pintu..."),
    ("Mário Cesariny", "Cesariny de Vasconcelos, Mário; Lisboa, Antón..."),
    ("Manuel Cargaleiro", "CARGALEIRO. (Manuel)"),
    ("Paula Rego", "Melo, João de (Texto); Rego, Paula (Ilust.)"),
    ("José-Augusto França", "Millares (artist) Franca, Jose-Augusto"),
    ("Rogério Abreu", "JANEIRO. (Maria João) e Rogério de Abreu."),
    ("Nadir Afonso", "Afonso, Nadir (Haakon Chevalier, tr.)"),
]
ERRADOS = [
    ("José de Guimarães", "junior, jose carlos guimaraes"),
    ("José de Guimarães", "Junior, Prof Jose Carlos Guimaraes"),
    ("José de Guimarães", "Guimarães, José Cláudio"),
    ("José de Guimarães", "O'Shea, José Roberto ; Guimaraes, Daniela Lapoli ; et al."),
    ("Almada Negreiros", "De Negreiros, A L Almada"),
    ("Almada Negreiros", "Negreiros, Paula Almada"),
    ("Vieira da Silva", "Silva, Augusto Vieira da"),
    ("Vieira da Silva", "Vieira da Silva, Ana Karina"),
    ("Júlio Pomar", "Gómez-Pomar Rodríguez, Julio"),
    ("Sofia Areal", "Ana Areal ; Liliana Coelho ; Sofia Rijo"),
    ("Rogério Abreu", "De Araújo Almeida Rogério ; Prado Abreu Reis Ricardo"),
    ("Alfredo Luz", "Luz, Alfredo Vieira da; Menano, António Augus..."),
]


def anuncio(i, titulo, autor):
    return ('<li id="product-%d"><i data-test-id="listing-item-%d"></i><a data-test-id="listing-title-link" href="/x/%d/bd">'
            '<h2>%s</h2></a><p data-test-id="listing-author">%s</p></li>' % (i, i, i, titulo, autor))


class Homonimos(unittest.TestCase):
    def test_certos(self):
        for artista, autor in CERTOS:
            with self.subTest(autor=autor):
                self.assertTrue(a._author_match(artista, autor))

    def test_errados(self):
        for artista, autor in ERRADOS:
            with self.subTest(autor=autor):
                self.assertFalse(a._author_match(artista, autor))

    def test_iberlibro(self):
        pagina = anuncio(1, "Economia para Administradores", "junior, jose carlos guimaraes") + \
            anuncio(2, "Esculturas", "Guimarães, José de") + anuncio(3, "José de Guimarães: Pinturas", "Pernes, Fernando")
        r = a.search_abebooks("José de Guimarães", "Todas", 60, lambda *x, **k: pagina.encode(), {})
        self.assertEqual([x["listing_id"] for x in r], ["2", "3"])


if __name__ == "__main__":
    unittest.main()
