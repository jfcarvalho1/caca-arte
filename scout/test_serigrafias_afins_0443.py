import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import Caca_Arte_Scout as app
import scout_runner

SITE = "https://www.serigrafiaseafins.pt/"
CSS = []


def at(cid, x, row):
    CSS.append(f'[data-mesh-id=g] > [id="{cid}"]{{position:relative;margin:0px 0px 0px 0;left:{x}px;grid-area:{row} / 1 / 9 / 2;}}')
    return cid


def text(cid, x, row, *lines):
    return f'<div id="{at(cid, x, row)}" data-testid="richTextElement">' + "".join(f"<p>{l}</p>" for l in lines) + "</div>"


def img(cid, x, row, name):
    return f'<div id="{at(cid, x, row)}"><img src="https://static.wixstatic.com/media/{name}.jpg/v1/fill/w_40/x.jpg"/></div>'


def sec(cid, *blocks):
    return f'<section id="{cid}">' + "".join(blocks) + "</section>"


WORK = ("<b>Técnica:</b> Serigrafia", "Dimensão: 24 x 34 cm")
PAGE = "".join([
    # duas colunas; referências por ordem trocada no HTML
    sec("comp-s1", img("comp-i1", 40, 1, "esq"), img("comp-i2", 540, 1, "dir"),
        text("comp-r2", 430, 2, "Referência: X2"), text("comp-r1", -50, 2, "Referência: X1"),
        text("comp-t1", 40, 3, "Título: Noite", *WORK, "Ano: 2007", "P.V.P. 1 100 €"),
        text("comp-t2", 540, 3, *WORK, "Ano: -", "P.V.P.: 480 € (sem moldura) 550€ (com moldura)")),
    # um só preço para duas obras, em duas secções
    sec("comp-s2", img("comp-i3", 10, 1, "a"), text("comp-r3", 15, 2, "Referência: X3")),
    sec("comp-s3", img("comp-i4", 500, 1, "b"), text("comp-r4", 510, 2, "Referência: X4"),
        text("comp-t3", 10, 3, "Coleção: Mares.", *WORK, "P.V.P. de cada serigrafia: 615 €")),
    sec("comp-s4", img("comp-i5", 10, 1, "c"), text("comp-t4", 500, 1, *WORK, "P.V.P.: 750 €", "ESGOTADO")),
    # mais imagens do que obras na coluna: fica sem imagem, não se adivinha
    sec("comp-s5", img("comp-i6", 10, 1, "d"), img("comp-i7", 10, 2, "e"), text("comp-t5", 10, 3, *WORK, "P.V.P.: 300 €")),
    sec("comp-s6", text("comp-b", 10, 1, "1965:", "Licenciou-se em Engenharia.")),
])
HOME = "".join(f'<a href="{SITE}{p}">x</a>' for p in
               ("serigrafias-artistas-a-c", "serigrafias-jose-de-guimaraes", "serigrafias-helena-vieira-da-silva", "serigrafias-joao-artur-da-silva"))


class T(unittest.TestCase):
    def setUp(self):
        self.get, self.urls = app.get, []
        page = "<style>" + "".join(CSS) + "</style>" + PAGE

        def fake(url, *a, **k):
            self.urls.append(url)
            return (HOME if url == SITE else page).encode()
        app.get = fake

    def tearDown(self):
        app.get = self.get

    def search(self, artist):
        return app.search_one("Serigrafias e Afins", artist, "Todas", 60, [])

    def test_obras(self):
        rows = self.search("José de Guimarães")
        got = [(r["title"], r["price"], r["image"].rsplit("/", 1)[-1], r["listing_id"]) for r in rows]
        self.assertEqual(got, [
            ("Noite · Serigrafia · 24 x 34 cm · 2007", 1100.0, "esq.jpg", "X1"),
            ("Serigrafia · 24 x 34 cm", 480.0, "dir.jpg", "X2"),
            ("Colecção Mares · Serigrafia · 24 x 34 cm", 615.0, "a.jpg", "X3"),
            ("Colecção Mares · Serigrafia · 24 x 34 cm", 615.0, "b.jpg", "X4"),
            ("Serigrafia · 24 x 34 cm", 300.0, "", "comp-t5")])
        self.assertEqual(len({scout_runner.key_of(r["url"]) for r in rows}), 5)  # não se confundem entre si

    def test_pagina_certa(self):
        self.search("Vieira da Silva")
        self.assertEqual(self.urls, [SITE, SITE + "serigrafias-helena-vieira-da-silva"])
        self.assertEqual(self.search("Kiki Lima"), [])

    def test_formato_mudou_e_falha(self):
        app.get = lambda *a, **k: b"<html></html>"
        with self.assertRaises(RuntimeError):
            self.search("José de Guimarães")

    def test_so_em_arte(self):
        self.assertEqual([a for a, s in scout_runner.AREAS.items() if "Serigrafias e Afins" in s], ["Arte"])

    def test_cesariny_em_todas_as_areas(self):  # pedido do dono, 30-12-2026
        self.assertNotIn("Mário Cesariny", scout_runner.ARTIST_AREAS)
        self.assertIn("Mário Cesariny", app.ARTISTS)


if __name__ == "__main__":
    unittest.main()
