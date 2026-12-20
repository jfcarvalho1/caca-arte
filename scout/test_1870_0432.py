import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scout_engine import adapters as a

RSS = b"""<?xml version="1.0"?><rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
<item><title>ESCULTURA AFRICANA &#8212; autografado por VESPEIRA</title><link>https://1870livros.com/a/</link>
<description>Livro.</description><content:encoded><![CDATA[<p>Marcelino Vespeira. Pre\xc3\xa7o: 160 euros</p><img src="https://i0.wp.com/x.jpg"/>]]></content:encoded></item>
<item><title>Outro livro Vespeira VENDIDO</title><link>https://1870livros.com/b/</link><description>Vespeira</description></item>
<item><title>Sem nada a ver</title><link>https://1870livros.com/c/</link><description>x</description></item>
<item><title>Vespeira catalogo</title><link>https://1870livros.com/d/</link><description>Vespeira</description></item>
</channel></rss>"""


class T(unittest.TestCase):
    def test_rss(self):
        def fetch(url, timeout=None, **k):
            if "feed=rss2" in url:
                return RSS
            return b'<div class="entry-content"><p>Vespeira 1970. 45 euros</p></div><meta property="og:image" content="https://i0.wp.com/d.jpg">'
        r = a.search_wp_rss_shop("Vespeira", "Todas", 60, fetch, {}, "https://1870livros.com", "1870 Livros")
        self.assertEqual([(x["title"][:10], x["price"]) for x in r], [("ESCULTURA ", 160.0), ("Vespeira c", 45.0)])
        self.assertEqual(r[1]["image"], "https://i0.wp.com/d.jpg")


if __name__ == "__main__":
    unittest.main()
