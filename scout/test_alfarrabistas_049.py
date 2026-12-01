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




CS = ('<table id="list_items"><tr><td><a href="/store/sku/1308JC003/desenhos"><img class="book_thumb" border="0"src="../imagens/1308/1308JC003_0.jpg" /></a></td><td>'
      '<a href="/store/sku/1308JC003/desenhos"><span class="book_author">ALMADA NEGREIROS. (José de)</span> <span class="book_title">DESENHOS.</span></a><br/>'
      '<span class="book_price">Preço: €6 000</span><span class="book_sku">Ref: 1308JC003</span></td>'
      '<td><a href="/store/sku/2/x"><span class="book_author"></span> <span class="book_title">NOTICIAS</span></a></td></tr></table>')
BAIRRO = ('<div class="card text-center janela_moldura"><img class="capa150 lazy" data-src="https://b.pt/i.webp" />'
          '<li class="list-group-item"><b>Titulo: </b> <p class="linkdestaque"><a href="https://b.pt/livro/detalhe/almada/1">ALMADA NEGREIROS</a></p></li>'
          '<li><b>Autor: </b> <p class="linkdestaque"><a href="x">Rui Mario Goncalves</a></p></li></div>')


class CastroBairro(unittest.TestCase):
    def test_castro_silva(self):
        pages = iter([CS.encode(), b"<table></table>"])
        r = a.search_castro_silva("Almada Negreiros", "Todas", 60, lambda u, t=None: next(pages), {})
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["price"], 6000.0)
        self.assertTrue(r[0]["image"].endswith("/imagens/1308/1308JC003_0.jpg"))

    def test_bairro(self):
        r = a.search_livraria_bairro("Almada Negreiros", "Todas", 60, lambda u, t=None: BAIRRO.encode(), {})
        self.assertEqual(r[0]["title"], "ALMADA NEGREIROS — Rui Mario Goncalves")




OL = ('<div class="thumbnail equal-height"><a href="https://www.livraria-olisipo.com/product_info.php?products_id=5239&amp;osCsid=x">'
      '<img src="images/thumbnails/thumb_1.jpg" alt=". ALMADA NEGREIROS. POESIA. Nº 41." /></a>'
      '<span class="autor_obra"></span><p class="preco" itemprop="price" content="40.00">40.00€</div>')
KH = ('<div class="book-box-title"> <a href="/detalhe/89058/12-desenhos-de-almada">12 DESENHOS DE ALMADA</a><br> <p style="x">Negreiros, Almada</p> </div>'
      '<div class="book-box-body"><a href="/detalhe/89058/12-desenhos-de-almada"><img src="/static/42603.png"></a></div>'
      '<div class="book-box-footer">80,00€ + <a href="#">PORTES</a></div>')


class OlisipoKhronos(unittest.TestCase):
    def test_olisipo(self):
        r = a.search_olisipo("Almada Negreiros", "Todas", 60, lambda u, t=None: OL.encode(), {})
        self.assertEqual((r[0]["price"], r[0]["url"]), (40.0, "https://www.livraria-olisipo.com/product_info.php?products_id=5239"))

    def test_khronos_nome_invertido(self):
        r = a.search_khronos("Almada Negreiros", "Todas", 60, lambda u, t=None, data=None: KH.encode(), {})
        self.assertEqual((r[0]["price"], r[0]["image"]), (80.0, "https://www.khronosbazaar.pt/static/42603.png"))


if __name__ == "__main__":
    unittest.main()
