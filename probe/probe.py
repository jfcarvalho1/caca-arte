import sys, re
sys.path.insert(0, "scout")
import Caca_Arte_Scout as app
for u in ["https://galeriasete.com/", "https://galeriasete.com/products.json?limit=3", "https://galeriasete.com/wp-json/wc/store/v1/products?search=Curado&per_page=5",
          "https://galeriasete.com/?s=Filipe+Curado", "https://galeriasete.com/?format=json"]:
    try:
        raw = app.get(u, 20).decode("utf-8", "replace"); low = raw.lower()
        plat = [k for k, p in {"shopify": "cdn.shopify", "woo": "woocommerce", "wix": "wix", "squarespace": "squarespace", "jumpseller": "jumpseller", "presta": "prestashop", "wp": "wp-content"}.items() if p in low]
        print("OK", u, len(raw), plat, low.count("curado"), (re.search(r"<title>(.*?)</title>", raw, re.S) or [None, ""])[1].strip()[:60])
        if "wc/store" in u or "products.json" in u: print("JSON", raw[:600])
        print("LINKS", [l for l in dict.fromkeys(re.findall(r'href="([^"]+)"', raw)) if re.search(r"curado|artist|artista|obra|loja|shop|product|produto|escultur", l, re.I)][:25])
    except Exception as e:
        print("NO", u, str(e)[:120])
