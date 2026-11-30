import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scout_engine import adapters as a

BN = ('<ul class="lots-list"><li id="lot-1"> <div class="image"><a href="https://www.bestnetleiloes.com/pt/leiloes/x/cruzeiro-seixas-1">'
      '<img width="150" src="https://www.bestnetleiloes.com/media/lots/1/a.jpg" alt="Cruzeiro Seixas" /></a></div>'
      '<div class="content"><div class="actions"><p class="price">95.00 EUR</p><p class="time-left">Restam 10 Dias</p></div>'
      '<div class="info"> Lote: 1 | Licitações: <span>0</span></div><h3> <a href="https://www.bestnetleiloes.com/pt/leiloes/x/cruzeiro-seixas-1" '
      'title="Cruzeiro Seixas"> Cruzeiro Seixas </a> </h3><div class="intro"><p>Cruzeiro Seixas</p> <p>Sem t&iacute;tulo</p> '
      '<p>Serigrafia 9/150</p></div><div class="state"> <strong>Estado:</strong> A Decorrer </div></div></li> '
      '<li id="lot-2"><h3><a href="https://www.bestnetleiloes.com/pt/leiloes/x/cruzeiro-seixas-2">Cruzeiro Seixas</a></h3>'
      '<p class="price">770.00 EUR</p><div class="state"> <strong>Estado:</strong> Terminado </div></li> </ul>')

VE = ('<h4>Próximos Leilões</h4><div class="card-lot"><a href="https://veritas.art/lot/sem-titulo-1/"><img src="https://veritas.art/i.jpg" alt=""></a>'
      '<div class="card-lot__author"><a href="https://veritas.art/lot/sem-titulo-1/"><b>Cruzeiro Seixas</b></a></div>'
      '<div class="card-lot__name"><a href="https://veritas.art/lot/sem-titulo-1/"> Sem título </a></div>'
      '<div class="card-lot__price"><b class="price"> 2.500 - 3.500 </b></div><em>Leilão 170</em></div>'
      '<h4>Leilões Terminados</h4><div class="card-lot"><a href="https://veritas.art/lot/velho/">x</a>'
      '<div class="card-lot__author"><b>Cruzeiro Seixas</b></div></div>')


class Leiloes(unittest.TestCase):
    def test_bestnet_so_lotes_a_decorrer(self):
        r = a.search_bestnet("Cruzeiro Seixas", "Todas", 60, lambda u, t=None: BN.encode(), {})
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["price"], 95.0)
        self.assertEqual(r[0]["title"], "Cruzeiro Seixas — Sem título · Serigrafia 9/150")

    def test_veritas_ignora_terminados(self):
        r = a.search_veritas("Cruzeiro Seixas", "Todas", 60, lambda u, t=None: VE.encode(), {})
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["price"], 2500.0)
        self.assertIn("2.500 - 3.500", r[0]["description"])


if __name__ == "__main__":
    unittest.main()
