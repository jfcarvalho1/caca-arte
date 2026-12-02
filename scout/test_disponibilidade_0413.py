import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import scout_runner as r


class SoDisponiveis(unittest.TestCase):
    def test_titulos_vendidos_saem(self):
        for t in ["CORPO VERDE - Vendido", "Sem título 100 x 120 cm | Não disponível", "Origem: Coleção privada",
                  "Obra reservada", "Print SOLD OUT"]:
            self.assertTrue(r.is_sold_text({"title": t}), t)

    def test_livro_esgotado_nas_livrarias_fica(self):
        # "esgotado" num livro antigo quer dizer fora de catálogo, não vendido
        self.assertFalse(r.is_sold_text({"title": "Serigrafia esgotada junto do editor"}))
        self.assertFalse(r.is_sold_text({"title": "Oinc! (Esgotado)"}))

    def test_ficha_esgotada(self):
        self.assertTrue(r.SOLD_PAGE.search('<link itemprop="availability" href="https://schema.org/OutOfStock">'))
        self.assertTrue(r.SOLD_PAGE.search('<p class="stock out-of-stock">Esgotado</p>'))
        self.assertFalse(r.SOLD_PAGE.search('<a href="/esgotados">Livros esgotados</a> schema.org/InStock'))


if __name__ == "__main__":
    unittest.main()


class TipoEImprensaNacional(unittest.TestCase):
    def test_tipos(self):
        self.assertEqual(r.tipo_of({"title": "Júlio Pomar serigrafia assinada 45/100"}), "Serigrafia")
        self.assertEqual(r.tipo_of({"title": "Óleo sobre tela 50x60"}), "Pintura")
        self.assertEqual(r.tipo_of({"title": "Prato Bordalo Pinheiro em faiança"}), "Cerâmica e azulejo")
        self.assertEqual(r.tipo_of({"title": "50 Desenhos Júlio Resende INCM"}), "Reprodução ou cartaz")

    def test_incm_arte_sim_leis_e_moedas_nao(self):
        self.assertTrue(r.is_incm({"title": "Variações Camonianas - Imprensa Nacional Casa da Moeda, pasta com serigrafias"}))
        self.assertTrue(r.is_incm({"title": "Livro 50 Desenhos – Júlio Resende (INCM)"}))
        self.assertFalse(r.is_incm({"title": "Código Civil anotado - Imprensa Nacional"}))
        self.assertFalse(r.is_incm({"title": "Moedas 2 euros Casa da Moeda proof"}))
        self.assertTrue(r.is_incm({"title": "Variações Camonianas, pasta"}, from_collection=True))
