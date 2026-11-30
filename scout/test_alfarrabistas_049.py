import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scout_engine import adapters as a

WOO = ('<ul class="products"><li class="product type-product instock"><a href="https://x.pt/produto/almada-1/">'
       '<img src="https://x.pt/a.jpg"><h2 class="woocommerce-loop-product__title">Almada Negreiros &#8211; K4</h2>'
       '<span class="price"><bdi>15,00&nbsp;&euro;</bdi></span></a></li>'
       '<li class="product type-product outofstock"><a href="https://x.pt/produto/almada-2/">'
       '<h2 class="woocommerce-loop-product__title">Almada Negreiros esgotado</h2></a></li></ul>')
JS = ('<div class="product-block text-center"><a href="/almada-africano"><img src="https://cdn/1.jpg"></a>'
      '<h4><a href="/almada-africano">ALMADA NEGREIROS AFRICANO</a></h4><span class="product-block-list">9,54€</span></div>')


class Alfarrabistas(unittest.TestCase):
    def test_woo_html(self):
        r = a.search_woo_html("Almada Negreiros", "Todas", 60, lambda u, t=None: WOO.encode(), {}, "https://x.pt", "X")
        self.assertEqual([(x["title"], x["price"]) for x in r], [("Almada Negreiros – K4", 15.0)])

    def test_jumpseller(self):
        r = a.search_jumpseller("Almada Negreiros", "Todas", 60, lambda u, t=None: JS.encode(), {}, "https://l.com", "L")
        self.assertEqual((r[0]["url"], r[0]["price"]), ("https://l.com/almada-africano", 9.54))


if __name__ == "__main__":
    unittest.main()
