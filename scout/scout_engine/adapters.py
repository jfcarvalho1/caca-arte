# -*- coding: utf-8 -*-
"""Adaptadores directos da Caça à Arte Scout (versão 0.4.0).

Cada adaptador recebe uma função ``fetch(url, timeout)`` que devolve bytes.
Assim o mesmo código serve a aplicação, os testes offline (respostas
simuladas) e o diagnóstico real de fontes no computador do utilizador.

Regras seguidas em todos os adaptadores:
* nunca inventar campos: o que não existe fica vazio;
* não contornar login, CAPTCHA nem bloqueios;
* paginação sempre limitada (sem ciclos infinitos);
* uma falha técnica levanta excepção; zero anúncios devolve lista vazia.
"""
import html
import json
import re
import unicodedata
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urljoin, urlparse, urlencode

# --------------------------------------------------------------------------
# Utilitários comuns
# --------------------------------------------------------------------------

def fold(value):
    value = unicodedata.normalize("NFKD", str(value or "").casefold())
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", value).strip()


def slugify(value):
    value = fold(value)
    return re.sub(r"[^a-z0-9]+", "-", value).strip("-")


def clean_text(value):
    value = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    return re.sub(r"\s+", " ", value).strip()


def parse_price(text):
    """Extrai um preço em euros de texto livre. Devolve float ou None."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    m = re.search(r"(?:€\s?(\d[\d\s.,]*)|(\d[\d\s.,]*)\s?(?:€|eur\b))", str(text), re.I)
    if not m:
        return None
    token = (m.group(1) or m.group(2) or "").replace(" ", "").replace(" ", "")
    token = token.strip(".,")
    if "," in token and "." in token:
        if token.rfind(",") > token.rfind("."):
            token = token.replace(".", "").replace(",", ".")
        else:
            token = token.replace(",", "")
    elif "," in token:
        head, _, tail = token.rpartition(",")
        token = head.replace(",", "") + ("." + tail if len(tail) <= 2 else tail)
    elif token.count(".") >= 1:
        head, _, tail = token.rpartition(".")
        if len(tail) == 3:  # 1.800 -> milhares
            token = token.replace(".", "")
    try:
        return float(token)
    except ValueError:
        return None


def price_text(price):
    if price is None:
        return "Preço não indicado"
    return "€" + format(price, ",.2f").replace(",", "X").replace(".", ",").replace("X", ".")


def artist_in(artist, text):
    """Correspondência estrita (sem acentos/capitalização) do artista no texto."""
    a = fold(artist).replace("-", " ")  # "Souza-Cardoso" = "Souza Cardoso"
    return bool(a) and a in fold(text).replace("-", " ")


WANTED_AD = re.compile(r"\b(compro|procuro|procura-se|troco|wanted)\b", re.I)
JUNK_USED = re.compile(
    r"\b(m[oó]vel|mob[ií]lia|sof[aá]|cadeira|mesa de|lou[cç]a|talheres|"
    r"roupa|sapatos|carro|mota|apartamento|moradia|terreno|arrendamento|servi[cç]os)\b",
    re.I,
)


def _walk(obj):
    """Percorre recursivamente estruturas JSON."""
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from _walk(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _walk(value)


def _json_after(raw, marker):
    """Lê o objecto/cadeia JSON que se segue a ``marker`` numa página."""
    i = raw.find(marker)
    if i < 0:
        return None
    rest = raw[i + len(marker):].lstrip(" =\t\r\n")
    decoder = json.JSONDecoder()
    try:
        value, _ = decoder.raw_decode(rest)
    except ValueError:
        return None
    if isinstance(value, str):  # estado serializado duas vezes (OLX)
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value


def _next_data(raw):
    m = re.search(r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', raw, re.S | re.I)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


class _AnchorParser(HTMLParser):
    """Recolhe todas as âncoras com href, texto e posição aproximada."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.anchors = []
        self._stack = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._stack.append({"href": dict(attrs).get("href", ""), "text": [], "pos": self.getpos()})
        elif tag == "img" and self._stack:
            a = dict(attrs)
            self._stack[-1].setdefault("img", a.get("src") or a.get("data-src") or "")
            self._stack[-1]["text"].append(a.get("alt") or "")

    def handle_endtag(self, tag):
        if tag == "a" and self._stack:
            item = self._stack.pop()
            item["text"] = re.sub(r"\s+", " ", " ".join(item["text"])).strip()
            self.anchors.append(item)

    def handle_data(self, data):
        for item in self._stack:
            item["text"].append(data)


def anchors(raw):
    p = _AnchorParser()
    try:
        p.feed(raw)
    except Exception:
        pass
    return p.anchors


def meta_content(raw, *keys):
    for key in keys:
        for pattern in (
            r'<meta\b[^>]*(?:property|name)=["\']' + re.escape(key) + r'["\'][^>]*content=["\']([^"\']*)["\']',
            r'<meta\b[^>]*content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']' + re.escape(key) + r'["\']',
        ):
            m = re.search(pattern, raw, re.I | re.S)
            if m and m.group(1).strip():
                return html.unescape(m.group(1)).strip()
    return ""


def enrich_detail(item, fetch, timeout=14):
    """Completa um resultado com a ficha individual (og:*, JSON-LD Product).

    Só preenche campos vazios. Devolve (item, texto_da_ficha)."""
    try:
        raw = fetch(item["url"], timeout).decode("utf-8", "replace")
    except Exception:
        return item, ""
    title = meta_content(raw, "og:title", "twitter:title")
    desc = meta_content(raw, "og:description", "description", "twitter:description")
    image = meta_content(raw, "og:image", "twitter:image")
    price = None
    currency = ""
    for block in re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', raw, re.I | re.S):
        try:
            data = json.loads(html.unescape(block))
        except ValueError:
            continue
        for obj in _walk(data):
            typ = obj.get("@type", "")
            typ = typ if isinstance(typ, list) else [typ]
            if not any("Product" in str(t) or "Book" in str(t) or "VisualArtwork" in str(t) for t in typ):
                continue
            title = title or str(obj.get("name") or "")
            desc = desc or str(obj.get("description") or "")
            im = obj.get("image")
            if not image and im:
                image = im[0] if isinstance(im, list) else (im.get("url") if isinstance(im, dict) else im)
            offers = obj.get("offers") or {}
            if isinstance(offers, list):
                offers = offers[0] if offers else {}
            if isinstance(offers, dict) and price is None and offers.get("price") not in (None, ""):
                try:
                    price = float(str(offers.get("price")).replace(",", "."))
                    currency = str(offers.get("priceCurrency") or "")
                except ValueError:
                    pass
    if price is None:
        price = parse_price(meta_content(raw, "product:price:amount", "og:price:amount") + " €") \
            if meta_content(raw, "product:price:amount", "og:price:amount") else None
    if not item.get("image") and image:
        item["image"] = urljoin(item["url"], str(image))
    if not item.get("description") and desc:
        item["description"] = clean_text(desc)[:400]
    if (not item.get("title") or item["title"].startswith("Obra de ")) and title:
        item["title"] = clean_text(title)[:220]
    if item.get("price") is None and price is not None:
        item["price"] = price
        item["price_text"] = price_text(price)
        item["currency"] = currency or "EUR"
    return item, clean_text(raw)


def make_item(artist, source, title, url, price=None, image="", description="",
              availability="", shipping="Envio para Portugal por confirmar", **extra):
    item = {
        "artist": artist, "title": clean_text(title)[:220] or url, "price": price,
        "price_text": price_text(price), "currency": "EUR" if price is not None else "",
        "url": url, "image": image or "", "description": clean_text(description)[:400],
        "source": source, "availability": availability or "Confirmar disponibilidade no anúncio",
        "shipping": shipping,
    }
    item.update({k: v for k, v in extra.items() if v not in (None, "")})
    return item


def category_ok(category, text, patterns):
    if category in ("", "Todas"):
        return True
    pattern = patterns.get(category, r".")
    return bool(re.search(fold(pattern), fold(text), re.I))


# --------------------------------------------------------------------------
# OLX Portugal: página pública de pesquisa /ads/q-<termo>/
# --------------------------------------------------------------------------

def _olx_ads_from_state(raw):
    state = _json_after(raw, "window.__PRERENDERED_STATE__")
    if state is None:
        return []
    ads = []
    for obj in _walk(state):
        url = obj.get("url") if isinstance(obj.get("url"), str) else ""
        if obj.get("title") and "/d/anuncio/" in url:
            ads.append(obj)
    return ads


def _olx_photo(photos):
    if not photos:
        return ""
    first = photos[0]
    if isinstance(first, dict):
        first = first.get("link") or first.get("url") or ""
    return str(first).replace("{width}", "600").replace("{height}", "450")


def _olx_price(ad):
    price = ad.get("price")
    if isinstance(price, dict):
        reg = price.get("regularPrice") or {}
        if isinstance(reg, dict) and reg.get("value") not in (None, ""):
            try:
                return float(reg["value"])
            except (TypeError, ValueError):
                pass
        return parse_price(price.get("displayValue"))
    return parse_price(price)


def parse_olx_page(raw):
    """Devolve lista de anúncios normalizados (sem filtro de artista)."""
    out = []
    for ad in _olx_ads_from_state(raw):
        loc = ad.get("location") or {}
        out.append({
            "id": str(ad.get("id") or ""), "title": ad.get("title", ""),
            "url": urljoin("https://www.olx.pt", ad.get("url", "")),
            "description": clean_text(ad.get("description", "")),
            "price": _olx_price(ad), "image": _olx_photo(ad.get("photos")),
            "published": ad.get("createdTime") or ad.get("lastRefreshTime") or "",
            "location": loc.get("cityName", "") if isinstance(loc, dict) else "",
        })
    if out:
        return out
    # Alternativa HTML: cartões com ligação /d/anuncio/
    seen = set()
    for a in anchors(raw):
        href = a.get("href", "")
        if "/d/anuncio/" not in href or not a["text"]:
            continue
        url = urljoin("https://www.olx.pt", href.split("?")[0])
        if url in seen:
            continue
        seen.add(url)
        pos = raw.find(href)
        ctx = clean_text(raw[pos:pos + 2500]) if pos >= 0 else ""
        m = re.search(r"-ID([A-Za-z0-9]+)\.html", url)
        out.append({"id": m.group(1) if m else "", "title": a["text"], "url": url, "description": "",
                    "price": parse_price(ctx[:400]), "image": a.get("img", ""), "published": "", "location": ""})
    return out


def search_olx(artist, category, limit, fetch, patterns, max_pages=3):
    base = "https://www.olx.pt/ads/q-" + quote(slugify(artist)) + "/"
    results, seen = [], set()
    pages_ok = 0
    last_error = None
    for page in range(1, max_pages + 1):
        url = base if page == 1 else base + "?page=" + str(page)
        try:
            raw = fetch(url, 15).decode("utf-8", "replace")
        except Exception as exc:
            last_error = exc
            break
        if re.search(r"captcha|verify you are human", raw, re.I) and "/d/anuncio/" not in raw:
            raise RuntimeError("OLX apresentou página de verificação (CAPTCHA); não contornado")
        pages_ok += 1
        ads = parse_olx_page(raw)
        new = 0
        for ad in ads:
            if ad["url"] in seen:
                continue
            seen.add(ad["url"])
            new += 1
            text = ad["title"] + " " + ad["description"]
            if not artist_in(artist, ad["title"]) and not artist_in(artist, ad["description"][:300]):
                continue
            if WANTED_AD.search(ad["title"]) or JUNK_USED.search(ad["title"]):
                continue
            if not category_ok(category, text, patterns):
                continue
            results.append(make_item(
                artist, "OLX", ad["title"], ad["url"], ad["price"], ad["image"], ad["description"],
                availability="Anúncio activo na pesquisa OLX", listing_id=ad["id"],
                published=ad["published"], location=ad["location"]))
        if new == 0 or len(results) >= limit:
            break
    if pages_ok == 0:
        raise RuntimeError("OLX inacessível: %s" % last_error)
    return results[:limit]


# --------------------------------------------------------------------------
# CustoJusto: /portugal/q/<termo>
# --------------------------------------------------------------------------

_CJ_AD = re.compile(r"(?:https?://www\.custojusto\.pt)?/[a-z0-9-]+/[a-z0-9/-]+-(\d{6,})(?:[/?#]|$)", re.I)


def parse_custojusto_page(raw):
    out, seen = [], set()
    data = _next_data(raw)
    if data:
        for obj in _walk(data):
            title = obj.get("title") or obj.get("subject")
            url = obj.get("url") or obj.get("link") or obj.get("href")
            if not (isinstance(title, str) and isinstance(url, str) and _CJ_AD.search(url)):
                continue
            full = urljoin("https://www.custojusto.pt", url)
            if full in seen:
                continue
            seen.add(full)
            img = obj.get("image") or obj.get("thumbnail") or obj.get("images") or ""
            if isinstance(img, list):
                img = img[0] if img else ""
            if isinstance(img, dict):
                img = img.get("url") or img.get("src") or ""
            price = obj.get("price")
            price = parse_price(price) if not isinstance(price, (int, float)) else float(price)
            if price is None and isinstance(obj.get("price"), dict):
                price = parse_price(obj["price"].get("value") or obj["price"].get("label"))
            out.append({"id": _CJ_AD.search(url).group(1), "title": title, "url": full,
                        "description": clean_text(obj.get("description") or obj.get("body") or ""),
                        "price": price, "image": str(img or "")})
    if out:
        return out
    for a in anchors(raw):
        href = a.get("href", "")
        m = _CJ_AD.search(href)
        if not m or not a["text"]:
            continue
        full = urljoin("https://www.custojusto.pt", href.split("?")[0])
        if full in seen:
            continue
        seen.add(full)
        pos = raw.find(href)
        ctx = clean_text(raw[pos:pos + 2000]) if pos >= 0 else ""
        out.append({"id": m.group(1), "title": a["text"], "url": full, "description": "",
                    "price": parse_price(ctx[:300]), "image": a.get("img", "")})
    return out


def search_custojusto(artist, category, limit, fetch, patterns, max_pages=2):
    base = "https://www.custojusto.pt/portugal/q/" + quote(fold(artist))
    results, seen, pages_ok, last_error = [], set(), 0, None
    for page in range(1, max_pages + 1):
        url = base if page == 1 else base + "?o=" + str(page)
        try:
            raw = fetch(url, 15).decode("utf-8", "replace")
        except Exception as exc:
            last_error = exc
            break
        pages_ok += 1
        new = 0
        for ad in parse_custojusto_page(raw):
            if ad["url"] in seen:
                continue
            seen.add(ad["url"])
            new += 1
            # A pesquisa do CustoJusto é muito permissiva (devolve casas e carros):
            # exigir o nome do artista no título ou descrição.
            if not (artist_in(artist, ad["title"]) or artist_in(artist, ad["description"])):
                continue
            if WANTED_AD.search(ad["title"]) or JUNK_USED.search(ad["title"]):
                continue
            if not category_ok(category, ad["title"] + " " + ad["description"], patterns):
                continue
            results.append(make_item(artist, "CustoJusto", ad["title"], ad["url"], ad["price"], ad["image"],
                                     ad["description"], availability="Anúncio activo na pesquisa CustoJusto",
                                     listing_id=ad["id"]))
        if new == 0 or len(results) >= limit:
            break
    if pages_ok == 0:
        raise RuntimeError("CustoJusto inacessível: %s" % last_error)
    return results[:limit]


# --------------------------------------------------------------------------
# Galeria São Mamede: /listagem/artistas/<slug> -> /listagem/obras-de-arte/<slug>
# --------------------------------------------------------------------------

SOLD = re.compile(r"\b(vendid[oa]|esgotad[oa]|indispon[ií]vel|n[aã]o dispon[ií]vel|sold|out of stock)\b", re.I)


def parse_saomamede_artist(raw, page_url):
    works, seen = [], set()
    for a in anchors(raw):
        href = a.get("href", "")
        if "/listagem/obras-de-arte/" not in href:
            continue
        url = urljoin(page_url, href).split("#")[0]
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        if not slug or slug == "obras-de-arte" or url in seen:
            continue
        seen.add(url)
        pos = raw.find(href)
        # O cartão termina onde começa a ligação da obra seguinte; assim o
        # "Vendido" de uma obra não contamina a vizinha.
        nxt = raw.find("/listagem/obras-de-arte/", pos + len(href)) if pos >= 0 else -1
        end = nxt if nxt > 0 else pos + 1500
        own = raw[pos:min(end, pos + 1500)] if pos >= 0 else ""
        ctx_raw = raw[max(0, pos - 300):min(end, pos + 1500)] if pos >= 0 else ""
        ctx = clean_text(own)
        img = a.get("img") or ""
        if not img:
            m = re.search(r'<img[^>]+(?:data-src|src)=["\']([^"\']+)["\']', ctx_raw, re.I)
            img = m.group(1) if m else ""
        works.append({"url": url, "title": a["text"], "context": ctx,
                      "image": urljoin(page_url, html.unescape(img)) if img else "",
                      "sold": bool(SOLD.search(ctx))})
    return works


def search_sao_mamede(artist, category, limit, fetch, patterns, enrich=True):
    page_url = "https://www.saomamede.com/listagem/artistas/" + slugify(artist)
    try:
        raw = fetch(page_url, 18).decode("utf-8", "replace")
    except Exception as exc:
        if "HTTP 404" in str(exc):
            return []  # artista não representado pela galeria
        raise
    works = parse_saomamede_artist(raw, page_url)
    if not works:
        if re.search(r"obras de arte", raw, re.I):
            return []  # página do artista existe, sem obras listadas
        raise RuntimeError("Página do artista sem secção de obras (artista inexistente ou site alterado)")
    results = []
    for w in works:
        if w["sold"]:
            continue
        title = w["title"] or w["url"].rsplit("/", 1)[-1].replace("-", " ").capitalize()
        item = make_item(artist, "Galeria São Mamede", title, w["url"], parse_price(w["context"][:200]),
                         w["image"], w["context"][:300], availability="Disponível segundo a página do artista")
        if enrich and (not item["image"] or item["price"] is None):
            item, _ = enrich_detail(item, fetch)
        if not category_ok(category, item["title"] + " " + item["description"], patterns):
            continue
        results.append(item)
        if len(results) >= limit:
            break
    return results


# --------------------------------------------------------------------------
# Livrarias com formulário de pesquisa: descoberta automática do formulário
# --------------------------------------------------------------------------

class _FormParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms = []
        self._cur = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._cur = {"action": a.get("action") or "", "method": (a.get("method") or "get").lower(),
                         "inputs": [], "text": []}
        elif self._cur is not None and tag in ("input", "select"):
            self._cur["inputs"].append({"tag": tag, "type": (a.get("type") or "text").lower(),
                                        "name": a.get("name") or "", "value": a.get("value") or "",
                                        "placeholder": a.get("placeholder") or "", "id": a.get("id") or ""})

    def handle_endtag(self, tag):
        if tag == "form" and self._cur is not None:
            self.forms.append(self._cur)
            self._cur = None


def discover_search_urls(raw, base, term):
    """Gera URLs de pesquisa GET a partir dos formulários públicos da página."""
    p = _FormParser()
    try:
        p.feed(raw)
    except Exception:
        pass
    urls = []
    for form in p.forms:
        if form["method"] != "get":
            continue
        texts = [i for i in form["inputs"] if i["tag"] == "input" and i["type"] in ("text", "search") and i["name"]]
        if not texts:
            continue
        # escolher o campo com mais "cara" de pesquisa
        def score(i):
            s = (i["name"] + " " + i["placeholder"] + " " + i["id"]).casefold()
            return any(k in s for k in ("pesq", "search", "query", "busca", "termo", "q", "s"))
        texts.sort(key=lambda i: not score(i))
        field = texts[0]
        params = [(i["name"], i["value"]) for i in form["inputs"]
                  if i["tag"] == "input" and i["type"] == "hidden" and i["name"]]
        params.append((field["name"], term))
        action = urljoin(base.rstrip("/") + "/", form["action"] or "")
        if urlparse(action).netloc.replace("www.", "") != urlparse(base).netloc.replace("www.", ""):
            continue
        urls.append(action.split("?")[0] + "?" + urlencode(params))
    return list(dict.fromkeys(urls))


MISSING_QUERY = re.compile(r"falta a pesquisa|pesquisa vazia|no search term|introduza (um|o) termo", re.I)


def search_bookshop_auto(artist, category, source, base, fetch, card_parser, patterns,
                         fallback_urls=(), limit=50, enrich_max=12):
    """Pesquisa uma livraria: formulário descoberto -> URLs conhecidos -> enriquecimento."""
    errors, tried, found = [], [], []
    candidates = []
    try:
        home = fetch(base, 15).decode("utf-8", "replace")
        candidates.extend(discover_search_urls(home, base, artist))
    except Exception as exc:
        errors.append("página inicial: %s" % exc)
    candidates.extend(u for u in fallback_urls if u not in candidates)
    loose = []
    ok_pages = 0
    for url in candidates:
        tried.append(url)
        try:
            raw = fetch(url, 15).decode("utf-8", "replace")
        except Exception as exc:
            errors.append("%s: %s" % (url, exc))
            continue
        found = card_parser(raw, base, artist)
        if not found and MISSING_QUERY.search(clean_text(raw)[:20000]):
            errors.append("%s: parâmetro de pesquisa não reconhecido pelo site" % url)
            continue
        ok_pages += 1
        if found:
            break
        if not loose:
            loose = card_parser(raw, base, "")  # cartões sem o nome do artista
    if not found and loose:
        # O cartão pode não repetir o autor: confirmar na ficha individual.
        for item in loose[:enrich_max]:
            item, text = enrich_detail(dict(item), fetch)
            if artist_in(artist, text):
                found.append(item)
    if not found and ok_pages == 0:
        raise RuntimeError("Fonte indisponível ou pesquisa não reconhecida: " + "; ".join(errors[-4:]))
    results = []
    for i, it in enumerate(found):
        item = make_item(artist, source, it.get("title", ""), it["url"], it.get("price"), it.get("image", ""),
                         it.get("description", ""), availability="Encontrado no catálogo; confirmar na ficha")
        if i < enrich_max and (not item["image"] or item["price"] is None):
            item, _ = enrich_detail(item, fetch)
        if not category_ok(category, item["title"] + " " + item["description"], patterns):
            # numa livraria tudo é livro: aceitar "Livros" mesmo sem palavra-chave
            if category != "Livros":
                continue
        results.append(item)
    results.sort(key=lambda x: (x["price"] is None, x["price"] or 0))
    return results[:limit]


# --------------------------------------------------------------------------
# Galerias de arte com motor directo (0.4.4) - estrutura verificada nos sites
# reais em 22-11-2026 a partir do navegador do utilizador.
# --------------------------------------------------------------------------

def _get_json(fetch, url, timeout=15):
    return json.loads(fetch(url, timeout).decode("utf-8", "replace"))


def search_shopify_store(artist, category, limit, fetch, patterns, base, source):
    """Loja Shopify genérica (Underdogs, ...): colecção do artista e/ou pesquisa da loja."""
    base = base.rstrip("/")
    products, errors, ok = {}, [], 0
    for page in range(1, 5):
        try:
            data = _get_json(fetch, f"{base}/collections/{slugify(artist)}/products.json?limit=250&page={page}")
            ok += 1
        except Exception as exc:
            errors.append(str(exc)); break
        rows = data.get("products") or []
        for p in rows:
            products[p.get("handle")] = p
        if len(rows) < 250:
            break
    if not products:
        last = fold(artist).split()[-1] if fold(artist).split() else artist
        for q in dict.fromkeys([artist, fold(artist), last]):
            try:
                data = _get_json(fetch, f"{base}/search/suggest.json?q={quote(q)}&resources[type]=product&resources[limit]=10")
                ok += 1
                for p in data.get("resources", {}).get("results", {}).get("products", []):
                    products[p.get("handle") or p.get("url")] = p
            except Exception as exc:
                errors.append(str(exc))
            if any(artist_in(artist, " ".join(str(p.get(k, "")) for k in ("title", "body_html", "body", "vendor")))
                   for p in products.values()):
                break
    if ok == 0:
        raise RuntimeError(f"{source} inacessível: " + "; ".join(errors[:2]))
    out = []
    for p in products.values():
        text = " ".join(str(p.get(k, "")) for k in ("title", "body_html", "body", "vendor", "product_type"))
        if not artist_in(artist, text):
            continue
        if "variants" in p and "handle" in p and any("available" in v for v in p.get("variants") or []):
            variants = [v for v in p.get("variants") or [] if v.get("available")]
            if not variants:
                continue
            price = min((float(v["price"]) for v in variants if v.get("price")), default=None)
            imgs = p.get("images") or []
            image = imgs[0].get("src", "") if imgs and isinstance(imgs[0], dict) else ""
            url = f"{base}/products/{p.get('handle')}"
        else:
            if p.get("available") is False:
                continue
            price = parse_price(str(p.get("price", "")) + " €")
            im = p.get("featured_image") or p.get("image") or ""
            image = im.get("url", "") if isinstance(im, dict) else str(im)
            url = urljoin(base + "/", (p.get("url") or "").split("?")[0])
        if image.startswith("//"):
            image = "https:" + image
        if not category_ok(category, text, patterns):
            continue
        title = p.get("title", "")
        body_lines = [clean_text(html.unescape(re.sub(r"<[^>]+>", " ", x))) for x in
                      re.split(r"<br\s*/?>|</p>|\n", p.get("body_html") or p.get("body") or "")]
        body_lines = [x for x in body_lines if x]
        if fold(title).strip() == fold(artist).strip() and body_lines:
            # Lojas que usam só o nome do artista como título (ex.: Clube Rastro):
            # junta a obra, a técnica e a medida que estão na descrição.
            extra = [x for x in body_lines if fold(x).strip() != fold(artist).strip()][:3]
            title = title + " — " + " · ".join(extra) if extra else title
        out.append(make_item(artist, source, title, url, price, image, " · ".join(body_lines),
                             availability="Disponível na loja online"))
    out.sort(key=lambda x: (x["price"] is None, x["price"] or 0))
    return out[:limit]


def search_woocommerce_store(artist, category, limit, fetch, patterns, base, source):
    """Loja WooCommerce com Store API pública (TwoArt, ...)."""
    base = base.rstrip("/")
    # Sem hífen, a loja encontra as duas grafias ("José-Augusto" e "José Augusto").
    data = _get_json(fetch, f"{base}/wp-json/wc/store/v1/products?search={quote(artist.replace('-', ' '))}&per_page=100")
    out = []
    for p in data if isinstance(data, list) else []:
        text = clean_text(p.get("name", "") + " " + p.get("description", "") + " " + p.get("short_description", ""))
        if not artist_in(artist, text) or p.get("is_in_stock") is False:
            continue
        if re.match(r"\s*(vendid|esgotad|reservad)", clean_text(p.get("name", "")), re.I):
            continue
        pr = p.get("prices") or {}
        price = None
        try:
            price = int(pr.get("price")) / (10 ** int(pr.get("currency_minor_unit", 2)))
        except (TypeError, ValueError):
            pass
        imgs = p.get("images") or []
        if not category_ok(category, text, patterns):
            continue
        out.append(make_item(artist, source, clean_text(p.get("name", "")), p.get("permalink", ""), price,
                             imgs[0].get("src", "") if imgs else "", text, availability="Em stock na loja online"))
    out.sort(key=lambda x: (x["price"] is None, x["price"] or 0))
    return out[:limit]


def search_cps(artist, category, limit, fetch, patterns, max_pages=5):
    """Centro Português de Serigrafia: /pt/search/?q=<artista>."""
    base = "https://www.cps.pt"
    out, seen = [], set()
    for page in range(1, max_pages + 1):
        url = f"{base}/pt/search/?q={quote(artist)}" + (f"&page={page}" if page > 1 else "")
        raw = fetch(url, 18).decode("utf-8", "replace")
        new = 0
        for m in re.finditer(r'<a href="(/pt/loja/[^"?#]+)">(.*?)</a>', raw, re.S):
            href, inner = m.group(1), m.group(2)
            if "ws-item-title" not in inner or href in seen:
                continue
            seen.add(href); new += 1
            title = clean_text((re.search(r'ws-item-category">(.*?)</div>', inner, re.S) or [None, ""])[1])
            who = clean_text((re.search(r'ws-item-title">(.*?)</h3>', inner, re.S) or [None, ""])[1])
            if not artist_in(artist, who + " " + title) or re.search(r"esgotad", clean_text(inner), re.I):
                continue
            pm = re.search(r'price-customer">(.*?)</span>', inner, re.S)
            img = re.search(r'<img src="([^"]+)"', inner)
            if not category_ok(category, title + " serigrafia", patterns):
                continue
            out.append(make_item(artist, "Centro Português de Serigrafia", title, base + href,
                                 parse_price(clean_text(pm.group(1)) if pm else ""),
                                 base + img.group(1) if img else "", f"{who}. Preço para sócios pode ser inferior.",
                                 availability="Disponível na loja do CPS"))
        if new == 0 or f"page={page + 1}" not in raw:
            break
    return out[:limit]


def search_art4all(artist, category, limit, fetch, patterns):
    """Art4All (OpenCart): index.php?route=product/search."""
    base = "https://www.art4all.pt"
    raw = fetch(f"{base}/index.php?route=product/search&search={quote(artist)}&limit=100", 18).decode("utf-8", "replace")
    out, seen = [], set()
    for block in raw.split('class="product-block-inner"')[1:]:
        m = re.search(r'href="([^"]*route=product/product[^"]*product_id=(\d+)[^"]*)"', block)
        if not m or m.group(2) in seen:
            continue
        seen.add(m.group(2))
        name = re.search(r'title="([^"]+)"', block)
        title = html.unescape(name.group(1)) if name else ""
        if not artist_in(artist, title) or re.search(r"esgotad|indispon", clean_text(block[:4000]), re.I):
            continue
        pm = re.search(r'class="price[^"]*">(.*?)</', block, re.S)
        img = re.search(r'<img src="([^"]+)"', block)
        if not category_ok(category, title + " serigrafia", patterns):
            continue
        url = f"{base}/index.php?route=product/product&product_id={m.group(2)}"
        out.append(make_item(artist, "Art4All", title, url, parse_price(clean_text(pm.group(1)) if pm else ""),
                             img.group(1) if img else "", "", availability="Disponível na loja Art4All", listing_id=m.group(2)))
    out.sort(key=lambda x: (x["price"] is None, x["price"] or 0))
    return out[:limit]


def search_culturas(artist, category, limit, fetch, patterns):
    """Culturas Galeria de Arte: /artistas -> artistas-<id>-<Nome> -> grelha de obras."""
    base = "https://www.culturas.pt/"
    raw = fetch(base + "artistas", 18).decode("utf-8", "replace")
    page = None
    for href in re.findall(r"href=['\"](artistas-\d+-[^'\"]+)['\"]", raw):
        if fold(html.unescape(href.split("-", 2)[2])) == fold(artist):
            page = href
            break
    if not page:
        return []  # artista não representado pela galeria
    raw = fetch(base + quote(html.unescape(page)), 18).decode("utf-8", "replace")
    out = []
    for block in raw.split("class='grelha-items'")[1:]:
        m = re.search(r"href='(detalhes-(\d+)-[^']*)'", block)
        if not m:
            continue
        title = clean_text((re.search(r"<h3 class='sub1'>(.*?)</h3>", block, re.S) or [None, ""])[1])
        tecnica = clean_text((re.search(r"<span class='texto'>(.*?)</span><br", block, re.S) or [None, ""])[1])
        pm = re.search(r"parte2_1_1'><span class='texto'>(.*?)</span>", block, re.S)
        img = re.search(r"<img src='(obras/[^']+)'", block)
        price_txt = clean_text(pm.group(1)) if pm else ""
        if re.search(r"vendid|reservad", price_txt + block[:3000], re.I):
            continue
        if not category_ok(category, title + " " + tecnica, patterns):
            continue
        out.append(make_item(artist, "Culturas Galeria", title, base + quote(html.unescape(m.group(1))),
                             parse_price(price_txt), base + img.group(1) if img else "", tecnica,
                             availability="Disponível na galeria", listing_id=m.group(2)))
    return out[:limit]


def search_wordpress_pages(artist, category, limit, fetch, patterns, base, source):
    """Galerias sem loja online (Galeria 111, In7Artes): páginas que mencionam o artista."""
    base = base.rstrip("/")
    data = _get_json(fetch, f"{base}/wp-json/wp/v2/search?search={quote(artist)}&per_page=20")
    out = []
    for p in data if isinstance(data, list) else []:
        title = clean_text(p.get("title", ""))
        if not artist_in(artist, title):
            continue
        out.append(make_item(artist, source, title, p.get("url", ""), None, "",
                             "Página da galeria (sem preço publicado; pedir informação)",
                             availability="Sem venda online: contactar a galeria"))
    return out[:limit]


# --------------------------------------------------------------------------
# Usados internacionais (0.4.7). Só pesquisas públicas; sem contornar bloqueios.
# --------------------------------------------------------------------------

def _used_ok(artist, category, title, desc, patterns):
    if not (artist_in(artist, title) or artist_in(artist, (desc or "")[:400])):
        return False
    if WANTED_AD.search(title) or JUNK_USED.search(title):
        return False
    return category_ok(category, title + " " + (desc or ""), patterns)


def parse_kleinanzeigen_page(raw):
    """Anúncios da página pública /s-<termo>/k0 do Kleinanzeigen (Alemanha)."""
    out = []
    for m in re.finditer(r'<article[^>]*data-adid="(\d+)"[^>]*data-href="([^"]+)"', raw):
        end = raw.find("</article>", m.end())
        blk = raw[m.start(): end if end > 0 else m.end() + 8000]
        title = desc = image = ""
        ld = re.search(r'<script type="application/ld\+json">(.*?)</script>', blk, re.S)
        if ld:
            try:
                d = json.loads(ld.group(1))
                title, desc, image = d.get("title", ""), d.get("description", ""), d.get("contentUrl", "")
            except ValueError:
                pass
        if not title:
            t = re.search(r'<h2[^>]*>(.*?)</h2>', blk, re.S)
            title = clean_text(re.sub(r"<[^>]+>", " ", html.unescape(t.group(1)))) if t else ""
        text = clean_text(re.sub(r"<[^>]+>", " ", html.unescape(blk)))
        pm = re.search(r"(\d[\d.]*(?:,\d{1,2})?)\s*€", text)
        price = parse_price(pm.group(0)) if pm else None
        loc = re.search(r'alt="[^"]*?\s((?:[A-ZÄÖÜ][\w-]+)(?:\s-\s[^"]+?))\sVorschau"', blk)
        out.append({"id": m.group(1), "url": urljoin("https://www.kleinanzeigen.de", m.group(2)),
                    "title": html.unescape(title), "description": desc, "image": image.replace("$_59", "$_35"),
                    "price": price, "location": (loc.group(1) + ", Alemanha") if loc else "Alemanha"})
    return out


def search_kleinanzeigen(artist, category, limit, fetch, patterns, max_pages=2):
    slug = slugify(artist)
    results, seen = [], set()
    for page in range(1, max_pages + 1):
        url = "https://www.kleinanzeigen.de/s-%s%s/k0" % ("seite:%d/" % page if page > 1 else "", quote(slug))
        raw = fetch(url, 20).decode("utf-8", "replace")
        if re.search(r"captcha", raw, re.I) and "data-adid" not in raw:
            raise RuntimeError("Kleinanzeigen pediu verificação (CAPTCHA); não contornado")
        ads = parse_kleinanzeigen_page(raw)
        new = [a for a in ads if a["url"] not in seen]
        for ad in new:
            seen.add(ad["url"])
            if _used_ok(artist, category, ad["title"], ad["description"], patterns):
                results.append(make_item(artist, "Kleinanzeigen", ad["title"], ad["url"], ad["price"], ad["image"],
                                         ad["description"], availability="Anúncio activo no Kleinanzeigen (Alemanha)",
                                         shipping="Vendedor na Alemanha; confirmar envio para Portugal",
                                         listing_id=ad["id"], location=ad["location"]))
        if not new or len(results) >= limit:
            break
    return results[:limit]


def search_marktplaats(artist, category, limit, fetch, patterns, base="https://www.marktplaats.nl",
                       source="Marktplaats", country="Países Baixos"):
    """API pública de pesquisa do Marktplaats (e 2dehands, mesma plataforma)."""
    results = []
    for offset in (0, 30):
        url = "%s/lrp/api/search?query=%s&limit=30&offset=%d" % (base, quote(artist), offset)
        data = json.loads(fetch(url, 20).decode("utf-8", "replace"))
        listings = data.get("listings") or []
        for ad in listings:
            title, desc = ad.get("title") or "", ad.get("description") or ""
            if not _used_ok(artist, category, title, desc, patterns) or re.search(r"verkoop je|verkoop jouw", title, re.I):
                continue
            info = ad.get("priceInfo") or {}
            cents = info.get("priceCents")
            price = cents / 100.0 if cents and info.get("priceType") in ("FIXED", "MIN_BID", "FAST_BID") else None
            imgs = ad.get("imageUrls") or []
            image = ("https:" + imgs[0]) if imgs and imgs[0].startswith("//") else (imgs[0] if imgs else "")
            loc = (ad.get("location") or {}).get("cityName") or ""
            note = " (licitação mínima)" if info.get("priceType") == "MIN_BID" else ""
            results.append(make_item(artist, source, title, urljoin(base, ad.get("vipUrl") or ""), price, image, desc,
                                     availability="Anúncio activo no %s%s" % (source, note),
                                     shipping="Vendedor em %s; confirmar envio para Portugal" % country,
                                     listing_id=ad.get("itemId"),
                                     location=(loc + ", " + country) if loc else country))
        if len(listings) < 30 or len(results) >= limit:
            break
    return results[:limit]


def search_wallapop(artist, category, limit, fetch, patterns):
    """API pública de pesquisa da Wallapop (Espanha; também tem anúncios em Portugal)."""
    url = ("https://api.wallapop.com/api/v3/search?keywords=%s&source=search_box"
           "&latitude=40.4168&longitude=-3.7038" % quote(artist))
    data = json.loads(fetch(url, 20).decode("utf-8", "replace"))
    items = (((data.get("data") or {}).get("section") or {}).get("payload") or {}).get("items") or []
    results = []
    for ad in items:
        title, desc = ad.get("title") or "", ad.get("description") or ""
        if (ad.get("reserved") or {}).get("flag") or not _used_ok(artist, category, title, desc, patterns):
            continue
        pr = ad.get("price") or {}
        price = pr.get("amount") if isinstance(pr, dict) else pr
        imgs = ad.get("images") or []
        image = ((imgs[0].get("urls") or {}).get("medium") or "") if imgs else ""
        loc = ad.get("location") or {}
        country = {"PT": "Portugal", "ES": "Espanha"}.get(loc.get("country_code"), loc.get("country_code") or "Espanha")
        ship = ad.get("shipping") or {}
        shipping = ("Envio disponível pela Wallapop" if ship.get("item_is_shippable") and ship.get("user_allows_shipping")
                    else "Sem envio indicado; entrega em mão")
        published = ""
        if ad.get("created_at"):
            from datetime import datetime, timezone
            published = datetime.fromtimestamp(ad["created_at"] / 1000, timezone.utc).isoformat(timespec="seconds")
        results.append(make_item(artist, "Wallapop", title,
                                 "https://es.wallapop.com/item/" + str(ad.get("web_slug") or ad.get("id")),
                                 float(price) if price else None, image, desc,
                                 availability="Anúncio activo na Wallapop", shipping=shipping,
                                 listing_id=ad.get("id"), published=published,
                                 location=", ".join(x for x in (loc.get("city"), country) if x)))
    return results[:limit]


def parse_vinted_catalog(raw):
    """Cartões da página pública de pesquisa da Vinted (/catalog?search_text=)."""
    out, seen = [], set()
    for m in re.finditer(r'data-testid="product-item-id-(\d+)--image"', raw):
        iid = m.group(1)
        if iid in seen:
            continue
        blk = raw[m.start(): m.start() + 3000]
        img = re.search(r'<img src="([^"]+)" alt="([^"]*)"', blk)
        href = re.search(r'href="(/items/%s-[^"?]+)' % iid, blk)
        if not (img and href):
            continue
        seen.add(iid)
        alt = html.unescape(img.group(2))
        title = re.split(r",\s*(?:Estado|Condition|Tamanho|Size):", alt)[0]
        prices = re.findall(r"(\d+(?:[.,]\d{1,2})?)\s*€", alt)
        price = float(prices[0].replace(",", ".")) if prices else None
        cond = re.search(r"Estado:\s*([^,]+)", alt)
        out.append({"id": iid, "url": "https://www.vinted.pt" + href.group(1), "title": title,
                    "image": html.unescape(img.group(1)), "price": price,
                    "description": ("Estado: " + cond.group(1)) if cond else ""})
    return out


def search_vinted(artist, category, limit, fetch, patterns):
    url = "https://www.vinted.pt/catalog?search_text=%s&order=newest_first" % quote(artist)
    raw = fetch(url, 25).decode("utf-8", "replace")
    if "product-item-id-" not in raw and re.search(r"captcha|datadome|cf-chl", raw, re.I):
        raise RuntimeError("Vinted pediu verificação; não contornado")
    results = []
    for ad in parse_vinted_catalog(raw):
        if _used_ok(artist, category, ad["title"], "", patterns):
            results.append(make_item(artist, "Vinted", ad["title"], ad["url"], ad["price"], ad["image"],
                                     ad["description"], availability="Anúncio activo na Vinted",
                                     shipping="Envio pela Vinted (portes e protecção do comprador à parte)",
                                     listing_id=ad["id"]))
    return results[:limit]


# --------------------------------------------------------------------------
# eBay: API oficial Browse (gratuita). Precisa de EBAY_APP_ID e EBAY_CERT_ID.
# --------------------------------------------------------------------------

# Sem Alemanha, Bélgica e França (pedido do utilizador em 30-11-2026).
# eBay de todo o mundo, sem Alemanha, Áustria, Suíça, Bélgica e França (pedido do dono).
# O eBay devolve praticamente os mesmos anúncios (de todo o mundo) em qualquer país;
# 4 sites chegam e poupam pedidos à API (limite diário).
EBAY_MARKETPLACES = (("EBAY_ES", "eBay Espanha"), ("EBAY_GB", "eBay Reino Unido"),
                     ("EBAY_US", "eBay EUA"), ("EBAY_IT", "eBay Itália"))
_EBAY_TOKEN = {}
# Categoria "Livros, revistas e BD" em cada eBay (para a área Livros).
EBAY_BOOK_CATS = {"EBAY_GB": "266"}  # nos restantes é a 267
NO_PT_SHIPPING = "⚠ Sem envio para Portugal indicado — perguntar ao vendedor"


def ebay_token(fetch, app_id, cert_id):
    import base64, time as _t
    tok = _EBAY_TOKEN.get(app_id)
    if tok and tok[1] > _t.time() + 60:
        return tok[0]
    auth = base64.b64encode(("%s:%s" % (app_id, cert_id)).encode()).decode()
    raw = fetch("https://api.ebay.com/identity/v1/oauth2/token", 20,
                data={"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"},
                extra_headers={"Authorization": "Basic " + auth})
    d = json.loads(raw.decode("utf-8", "replace"))
    if not d.get("access_token"):
        raise RuntimeError("eBay recusou as chaves: %s" % (d.get("error_description") or d.get("error") or "?"))
    _EBAY_TOKEN[app_id] = (d["access_token"], _t.time() + int(d.get("expires_in", 7200)))
    return d["access_token"]


EBAY_PAGES = 2  # até 200 anúncios por país e por pesquisa


EBAY_BOOK_WORDS = re.compile(r"book|libr|livr|magazin|revist|comic|catalog|antiquarian", re.I)


def _ebay_is_book(it):
    cats = " ".join(c.get("categoryName", "") for c in it.get("categories") or [])
    return bool(EBAY_BOOK_WORDS.search(cats))


def _ebay_page(fetch, token, market, query, books, only_pt, offset=0):
    url = ("https://api.ebay.com/buy/browse/v1/item_summary/search?q=%s&limit=100&offset=%d"
           % (quote('"%s"' % query), offset))
    if only_pt:
        url += "&filter=deliveryCountry:PT"
    if books:
        url += "&category_ids=" + EBAY_BOOK_CATS.get(market, "267")
    d = json.loads(fetch(url, 25, extra_headers={
        "Authorization": "Bearer " + token, "X-EBAY-C-MARKETPLACE-ID": market,
        "X-EBAY-C-ENDUSERCTX": "contextualLocation=country=PT"}).decode("utf-8", "replace"))
    return d.get("itemSummaries") or [], int(d.get("total") or 0)


def search_ebay(artist, category, limit, fetch, patterns, app_id, cert_id, books=False):
    """eBay de vários países. Primeiro os anúncios que enviam para Portugal; depois os
    restantes, com a nota de que é preciso perguntar ao vendedor se envia."""
    if not (app_id and cert_id):
        raise RuntimeError("eBay sem chaves da API (EBAY_APP_ID / EBAY_CERT_ID)")
    token = ebay_token(fetch, app_id, cert_id)
    results, seen, errors = [], set(), []
    # Com e sem acentos: muitos vendedores escrevem "Jose de Guimaraes".
    plain = fold(artist).title() if fold(artist) != artist.casefold() else ""
    queries = [artist] + ([plain] if plain else [])
    for market, label in EBAY_MARKETPLACES:
      for query in queries:
        for only_pt in (True, False):
            summaries = []
            try:
                for page in range(EBAY_PAGES):
                    rows, total = _ebay_page(fetch, token, market, query, books, only_pt, page * 100)
                    summaries += rows
                    if len(rows) < 100 or (page + 1) * 100 >= total:
                        break
            except Exception as exc:  # um país com problema não estraga os outros
                errors.append("%s: %s" % (market, exc))
                if not summaries:
                    break
            for it in summaries:
                title = it.get("title") or ""
                link = (it.get("itemWebUrl") or "").split("?")[0]
                key = it.get("legacyItemId") or it.get("itemId") or link
                if not link or key in seen or not _used_ok(artist, category, title, it.get("shortDescription") or "", patterns):
                    continue
                if books and it.get("categories") and not _ebay_is_book(it):
                    continue  # na área Livros só entram livros, revistas e catálogos
                seen.add(key)
                pr = it.get("price") or {}
                price = None
                if pr.get("currency") == "EUR":
                    price = float(pr["value"])
                elif pr.get("convertedFromCurrency") == "EUR":
                    price = float(pr["convertedFromValue"])
                other = "" if price is not None or not pr else " Preço original: %s %s." % (pr.get("value"), pr.get("currency"))
                if only_pt:
                    so = (it.get("shippingOptions") or [{}])[0]
                    cost = (so.get("shippingCost") or {})
                    ship = ("Envio para Portugal: %s %s" % (cost.get("value"), cost.get("currency"))
                            if cost.get("value") is not None else "Envia para Portugal (portes no anúncio)")
                else:
                    ship = NO_PT_SHIPPING
                loc = it.get("itemLocation") or {}
                bid = "AUCTION" in (it.get("buyingOptions") or [])
                results.append(make_item(
                    artist, "eBay", title, link, price, (it.get("image") or {}).get("imageUrl", ""),
                    (it.get("condition") or "") + "." + other,
                    availability="%s no %s" % ("Leilão" if bid else "À venda", label),
                    shipping=ship,
                    listing_id=it.get("legacyItemId") or it.get("itemId"),
                    published=it.get("itemCreationDate") or "",
                    location=", ".join(x for x in (loc.get("city"), loc.get("country")) if x)))
    if errors and not results and len(errors) >= len(EBAY_MARKETPLACES):
        raise RuntimeError("; ".join(errors)[:300])
    # Todos os anúncios encontrados (o limite geral das fontes cortava os sem envio para PT).
    return results


# --------------------------------------------------------------------------
# Leilões de arte (0.4.8): Bestnet Leilões e Veritas. Só lotes em curso.
# --------------------------------------------------------------------------

def _strip(s):
    return clean_text(html.unescape(re.sub(r"<[^>]+>", " ", s or "")))


def parse_bestnet(raw):
    out = []
    for m in re.finditer(r'<li id="lot-(\d+)">(.*?)</li>\s*(?=<li id="lot-|</ul>)', raw, re.S):
        blk = m.group(2)
        state = _strip((re.search(r'class="state">(.*?)</div>', blk, re.S) or [None, ""])[1]).replace("Estado:", "").strip()
        link = re.search(r'<h3>\s*<a href="([^"]+)"[^>]*>(.*?)</a>', blk, re.S)
        if not link:
            continue
        paras = [_strip(p) for p in re.findall(r"<p>(.*?)</p>", (re.search(r'class="intro">(.*?)</div>', blk, re.S) or [None, ""])[1], re.S)]
        paras = [p for p in paras if p]
        name = _strip(link.group(2))
        rest = [p for p in paras if p.casefold() != name.casefold()]
        price = (re.search(r'class="price">\s*([\d.,]+)\s*EUR', blk) or [None, None])[1]
        img = (re.search(r'<img[^>]*src="([^"]+)"', blk) or [None, ""])[1]
        bids = (re.search(r"Licita\w+:\s*<span>(\d+)</span>", blk) or [None, "0"])[1]
        left = _strip((re.search(r'class="time-left">(.*?)</p>', blk, re.S) or [None, ""])[1])
        out.append({"id": m.group(1), "url": link.group(1), "author": name,
                    "title": name + (" — " + " · ".join(rest[:2]) if rest else ""),
                    "description": " · ".join(rest), "price": float(price) if price else None,
                    "image": img, "state": state, "bids": bids, "left": left})
    return out


def search_bestnet(artist, category, limit, fetch, patterns):
    raw = fetch("https://www.bestnetleiloes.com/pesquisa?k=" + quote(artist).replace("%20", "+"), 25).decode("utf-8", "replace")
    results = []
    for lot in parse_bestnet(raw):
        if lot["state"].casefold() != "a decorrer":
            continue
        if not artist_in(artist, lot["author"] + " " + lot["description"]):
            continue
        if not category_ok(category, lot["title"] + " " + lot["description"], patterns):
            continue
        results.append(make_item(
            artist, "Bestnet Leilões", lot["title"], lot["url"], lot["price"], lot["image"], lot["description"],
            availability="Leilão online a decorrer (%s; %s licitações). Preço = licitação actual" % (lot["left"], lot["bids"]),
            shipping="Leiloeira em Portugal; confirmar envio e comissão", listing_id=lot["id"]))
    return results[:limit]


def parse_veritas_upcoming(raw):
    """Lotes da secção 'Próximos Leilões' da pesquisa da Veritas (ignora leilões terminados)."""
    start = raw.find("Próximos Leilões")
    end = raw.find("Leilões Terminados")
    part = raw[start:end] if start >= 0 and end > start else ""
    out = []
    for blk in re.split(r'<div class="card-lot">', part)[1:]:
        link = re.search(r'href="(https://veritas\.art/lot/[^"]+)"', blk)
        if not link:
            continue
        author = _strip((re.search(r'card-lot__author">(.*?)</div>', blk, re.S) or [None, ""])[1])
        name = _strip((re.search(r'card-lot__name">(.*?)</div>', blk, re.S) or [None, ""])[1])
        est = _strip((re.search(r'class="price">(.*?)</b>', blk, re.S) or [None, ""])[1])
        low = re.match(r"([\d.]+)", est)
        auction = _strip((re.search(r"<em>(.*?)</em>", blk) or [None, ""])[1])
        out.append({"url": link.group(1), "author": author, "title": (author + " — " + name).strip(" —"),
                    "price": float(low.group(1).replace(".", "")) if low else None, "estimate": est,
                    "image": (re.search(r'<img src="([^"]+)"', blk) or [None, ""])[1], "auction": auction})
    return out


def search_veritas(artist, category, limit, fetch, patterns):
    raw = fetch("https://veritas.art/search?q=" + quote(artist).replace("%20", "+"), 25).decode("utf-8", "replace")
    results = []
    for lot in parse_veritas_upcoming(raw):
        if not artist_in(artist, lot["author"] + " " + lot["title"]):
            continue
        results.append(make_item(
            artist, "Veritas Leilões", lot["title"], lot["url"], lot["price"], lot["image"],
            "Estimativa: €%s. %s" % (lot["estimate"], lot["auction"]),
            availability="Próximo leilão (preço = estimativa mínima)",
            shipping="Leiloeira em Lisboa; confirmar envio e comissão"))
    return results[:limit]


# --------------------------------------------------------------------------
# Alfarrabistas (0.4.9): WooCommerce em HTML e Jumpseller.
# --------------------------------------------------------------------------

def parse_woo_loop(raw, base):
    out, seen = [], set()
    for blk in re.split(r'<li[^>]*class="[^"]*\bproduct\b[^"]*"', raw)[1:]:
        blk = blk[:6000]
        link = re.search(r'<a[^>]*href="([^"]+/(?:produto|product|loja)/[^"]+)"', blk) or re.search(r'<a[^>]*href="([^"]+)"', blk)
        title = re.search(r'class="woocommerce-loop-product__title"[^>]*>(.*?)</h\d>', blk, re.S) or \
            re.search(r"<h[23][^>]*>(.*?)</h[23]>", blk, re.S)
        if not (link and title):
            continue
        url = urljoin(base, html.unescape(link.group(1)))
        if url in seen:
            continue
        seen.add(url)
        prices = re.findall(r'<bdi>(.*?)</bdi>', blk, re.S)
        price = parse_price(_strip(prices[-1]) if prices else _strip((re.search(r'class="price"[^>]*>(.*?)</span>\s*</span>', blk, re.S) or [None, ""])[1]))
        img = re.search(r'<img[^>]*(?:data-src|src)="([^"]+)"', blk)
        out.append({"url": url, "title": _strip(title.group(1)), "price": price,
                    "image": html.unescape(img.group(1)) if img else "",
                    "sold": bool(re.search(r"outofstock|esgotado", blk, re.I))})
    return out


def search_woo_html(artist, category, limit, fetch, patterns, base, source):
    raw = fetch("%s/?s=%s&post_type=product" % (base.rstrip("/"), quote(artist).replace("%20", "+")), 25).decode("utf-8", "replace")
    results = []
    for p in parse_woo_loop(raw, base):
        if p["sold"] or re.match(r"\s*(vendid|esgotad|reservad)", p["title"], re.I) or not artist_in(artist, p["title"]) or not category_ok(category, p["title"], patterns):
            continue
        results.append(make_item(artist, source, p["title"], p["url"], p["price"], p["image"],
                                 availability="À venda em %s" % source, shipping="Alfarrabista em Portugal"))
    return results[:limit]


def search_woo_any(artist, category, limit, fetch, patterns, base, source):
    """Tenta a API de loja WooCommerce; se não existir, lê a página de pesquisa."""
    try:
        r = search_woocommerce_store(artist, category, limit, fetch, patterns, base, source)
        if r:
            return r
    except Exception:
        pass
    return search_woo_html(artist, category, limit, fetch, patterns, base, source)


def search_jumpseller(artist, category, limit, fetch, patterns, base, source):
    raw = fetch("%s/search?q=%s" % (base.rstrip("/"), quote(artist).replace("%20", "+")), 25).decode("utf-8", "replace")
    results, seen = [], set()
    for blk in re.split(r'class="product-block[ "]', raw)[1:]:
        blk = blk[:5000]
        a = re.search(r'<h4><a href="([^"]+)">(.*?)</a></h4>', blk, re.S)
        if not a:
            continue
        url = urljoin(base, a.group(1))
        title = _strip(a.group(2))
        if url in seen or not artist_in(artist, title) or not category_ok(category, title, patterns):
            continue
        seen.add(url)
        if re.search(r"product-out-stock|esgotado", blk, re.I):
            continue
        price = parse_price(_strip((re.search(r'class="product-block-list">(.*?)</span>', blk, re.S) or [None, ""])[1]))
        img = re.search(r'<img[^>]*src="([^"]+)"', blk)
        results.append(make_item(artist, source, title, url, price, img.group(1) if img else "",
                                 availability="À venda em %s" % source, shipping="Alfarrabista em Portugal"))
    return results[:limit]


def search_castro_silva(artist, category, limit, fetch, patterns, max_pages=2):
    """Livraria Castro e Silva (loja ASP): pesquisa por palavra-chave, só livros em stock."""
    base = "https://www.castroesilva.com"
    results, seen = [], set()
    for page in range(1, max_pages + 1):
        url = "%s/store/listItems.asp?strSearch=%s&withStock=1%s" % (
            base, quote(artist).replace("%20", "+"), "&currentPage=%d" % page if page > 1 else "")
        raw = fetch(url, 25).decode("utf-8", "replace")
        cards = re.findall(r'<a href="(/store/sku/[^"]+)"><span class="book_author">(.*?)</span>\s*<span class="book_title">(.*?)</span></a>'
                           r'(.*?)(?=<a href="/store/sku/|</table>)', raw, re.S)
        if not cards:
            break
        for href, author, title, rest in cards:
            url = urljoin(base, href)
            author, title = _strip(author), _strip(title)
            if url in seen or not artist_in(artist, author + " " + title):
                continue
            seen.add(url)
            if not category_ok(category, author + " " + title, patterns):
                continue
            price = parse_price(_strip((re.search(r'class="book_price">(.*?)</span>', rest, re.S) or [None, ""])[1]))
            img = re.search(r'src="\.\./(imagens/[^"]+)"', raw[max(0, raw.find(href) - 400): raw.find(href) + 200])
            ref = _strip((re.search(r'class="book_sku">(.*?)</span>', rest, re.S) or [None, ""])[1])
            results.append(make_item(artist, "Livraria Castro e Silva", (author + " — " + title).strip(" —"), url, price,
                                     urljoin(base + "/store/", "../" + img.group(1)) if img else "", ref,
                                     availability="Em stock na Livraria Castro e Silva", shipping="Alfarrabista em Lisboa"))
        if len(results) >= limit:
            break
    return results[:limit]


def search_livraria_bairro(artist, category, limit, fetch, patterns):
    """Livraria do Bairro: pesquisa geral (tipo 6). A lista não mostra preço."""
    base = "https://www.livrariadobairro.pt"
    raw = fetch("%s/busca/6/1/%s" % (base, quote(artist).replace("%20", "+")), 25).decode("utf-8", "replace")
    results, seen = [], set()
    for blk in raw.split('<div class="card text-center janela_moldura">')[1:]:
        t = re.search(r'<b>Titulo: </b>\s*<p class="linkdestaque"><a href="([^"]+)">(.*?)</a>', blk, re.S)
        if not t or t.group(1) in seen:
            continue
        au = _strip((re.search(r'<b>Autor: </b>\s*<p class="linkdestaque"><a[^>]*>(.*?)</a>', blk, re.S) or [None, ""])[1])
        title = _strip(t.group(2))
        if not artist_in(artist, title + " " + au) or not category_ok(category, title + " " + au, patterns):
            continue
        seen.add(t.group(1))
        img = re.search(r'data-src="([^"]+)"', blk)
        results.append(make_item(artist, "Livraria do Bairro", title + (" — " + au if au else ""), t.group(1), None,
                                 img.group(1) if img else "", "Autor: " + au if au else "",
                                 availability="Na Livraria do Bairro (ver preço no site)", shipping="Livraria em Portugal"))
    return results[:limit]


# Outras palavras do nome completo dos artistas seguidos, tal como aparecem nos catálogos
# ("Negreiros, José de Almada"). Qualquer outra palavra indica outra pessoa.
FULL_NAME_WORDS = {
    "almada negreiros": {"jose", "sobral"},
    "vieira da silva": {"maria", "helena", "elena"},
    "cruzeiro seixas": {"artur", "manuel", "rodrigues"},
    "noronha da costa": {"luis"},
    "mario cesariny": {"vasconcelos"},
    "artur bual": {"mendes", "sousa"},
}
# Seguidos só pelo apelido: "Vieira da Silva, Ana Karina" contém o nome mas é outra pessoa.
SURNAME_ONLY = {"almada negreiros", "vieira da silva", "cruzeiro seixas", "noronha da costa"}
_NAME_PARTICLES = {"de", "da", "do", "das", "dos", "e"}


def _same_person(artist, name):
    """O nome tem todas as palavras do artista, por qualquer ordem, e nenhuma de outra pessoa."""
    wanted = set(re.findall(r"[a-z]+", fold(artist))) - _NAME_PARTICLES
    words = set(re.findall(r"[a-z]+", fold(name))) - _NAME_PARTICLES
    known = FULL_NAME_WORDS.get(fold(artist), set())
    allowed = known | {w[0] for w in known}
    return bool(wanted) and wanted <= words and words - wanted <= allowed


def _author_match(artist, author):
    """Compara com o campo do autor, aceitando o nome invertido dos catálogos
    ('Guimarães, José de'). Cada autor é visto em separado: 'Guimarães, José Carlos'
    ou 'Guimarães, Ana ; Silva, José' não são José de Guimarães."""
    if fold(artist) not in SURNAME_ONLY and artist_in(artist, author):
        return True
    for person in re.split(r"[;/|&]|\s(?:e|y|and|et)\s", author):
        names = [re.sub(r"\([^)]*\)?", " ", person),   # "Rego, Paula (Ilust.)"
                 re.sub(r"[()]", " ", person)]         # "CARGALEIRO. (Manuel)"
        names += re.split(r"\([^)]*\)?", person)       # "Millares (artist) Franca, Jose-Augusto"
        parts = person.split(",")
        if len(parts) > 2:                             # "Dora Vallier, Vieira da Silva, Guy Weelen"
            names += parts
        if any(_same_person(artist, n) for n in names):
            return True
    return False


def search_olisipo(artist, category, limit, fetch, patterns):
    """Livraria Olisipo (osCommerce): advanced_search_result.php?keywords=."""
    base = "https://www.livraria-olisipo.com"
    raw = fetch("%s/advanced_search_result.php?keywords=%s" % (base, quote(artist)), 25).decode("utf-8", "replace")
    results, seen = [], set()
    for blk in raw.split('<div class="thumbnail equal-height">')[1:]:
        blk = blk[:4000]
        link = re.search(r'href="(https://www\.livraria-olisipo\.com/product_info\.php\?products_id=(\d+))', blk)
        img = re.search(r'<img src="([^"]+)" alt="([^"]*)"', blk)
        if not link or link.group(2) in seen:
            continue
        seen.add(link.group(2))
        author = _strip((re.search(r'class="autor_obra">(.*?)</span>', blk, re.S) or [None, ""])[1])
        title = html.unescape(img.group(2)).strip(" .") if img else _strip((re.search(r'class="titulo_obra">(.*?)</span>', blk, re.S) or [None, ""])[1])
        if not (artist_in(artist, title) or _author_match(artist, author)) or not category_ok(category, title, patterns):
            continue
        pr = re.search(r'itemprop="price" content="([\d.]+)"', blk)
        results.append(make_item(artist, "Livraria Olisipo", (author + " — " + title).strip(" —"),
                                 "%s/product_info.php?products_id=%s" % (base, link.group(2)),
                                 float(pr.group(1)) if pr else None, urljoin(base + "/", img.group(1)) if img else "",
                                 availability="À venda na Livraria Olisipo", shipping="Alfarrabista em Lisboa"))
    return results[:limit]


def search_khronos(artist, category, limit, fetch, patterns):
    """Khronos Bazaar: formulário POST /pesquisa por autor."""
    base = "https://www.khronosbazaar.pt"
    raw = fetch(base + "/pesquisa", 25, data={"titulo": "", "autores": artist, "tema": ""}).decode("utf-8", "replace")
    results, seen = [], set()
    for blk in raw.split('<div class="book-box-title">')[1:]:
        blk = blk[:2500]
        a = re.search(r'<a href="(/detalhe/(\d+)/[^"]*)">(.*?)</a>', blk, re.S)
        if not a or a.group(2) in seen:
            continue
        seen.add(a.group(2))
        author = _strip((re.search(r"<p[^>]*>(.*?)</p>", blk, re.S) or [None, ""])[1])
        title = _strip(a.group(3))
        if not (artist_in(artist, title) or _author_match(artist, author)) or not category_ok(category, title, patterns):
            continue
        price = parse_price(_strip((re.search(r'class="book-box-footer">(.*?)<a', blk, re.S) or [None, ""])[1]))
        img = re.search(r'<img src="([^"]+)"', blk)
        results.append(make_item(artist, "Khronos Bazaar", title + (" — " + author if author else ""), base + a.group(1), price,
                                 urljoin(base, img.group(1)) if img else "",
                                 availability="À venda no Khronos Bazaar", shipping="Portes: 3 € em Portugal até 2 kg"))
    return results[:limit]


def search_squarespace_store(artist, category, limit, fetch, patterns, base, path, source):
    """Loja Squarespace (ex.: Galeria Nicolau Nasoni, /arte?format=json): só com stock."""
    results, seen, offset = [], set(), None
    for _ in range(5):
        url = "%s%s?format=json%s" % (base, path, "&offset=%s" % offset if offset else "")
        d = json.loads(fetch(url, 25).decode("utf-8", "replace"))
        for it in d.get("items") or []:
            title = it.get("title") or ""
            tags = " ".join(it.get("tags") or [])
            if it.get("id") in seen or not artist_in(artist, title + " " + tags):
                continue
            seen.add(it.get("id"))
            sc = it.get("structuredContent") or {}
            vs = [v for v in sc.get("variants") or [] if v.get("unlimited") or (v.get("qtyInStock") or 0) > 0]
            if not vs or not category_ok(category, title, patterns):
                continue
            v = vs[0]
            pm = v.get("salePriceMoney") if v.get("onSale") else v.get("priceMoney")
            price = float((pm or {}).get("value") or 0) or None
            body = clean_text(html.unescape(re.sub(r"<[^>]+>", " ", it.get("excerpt") or it.get("body") or "")))
            results.append(make_item(artist, source, title, base + (it.get("fullUrl") or ""), price,
                                     it.get("assetUrl") or "", body[:400],
                                     availability="Disponível na loja online", shipping="Galeria em Portugal"))
        pag = d.get("pagination") or {}
        if not pag.get("nextPage"):
            break
        offset = pag.get("nextPageOffset")
    return results[:limit]


def search_abebooks(artist, category, limit, fetch, patterns, base="https://www.iberlibro.com", source="IberLibro / AbeBooks"):
    """Pesquisa pública do IberLibro (AbeBooks em euros)."""
    raw = fetch("%s/servlet/SearchResults?kn=%s&sortby=17" % (base, quote(artist).replace("%20", "+")), 30).decode("utf-8", "replace")
    results = []
    for blk in re.split(r'<li id="product-\d+"', raw)[1:]:
        blk = blk[:15000]
        iid = re.search(r'data-test-id="listing-item-(\d+)"', blk)
        a = re.search(r'data-test-id="listing-title-link"[^>]*href="([^"]+)"[^>]*>\s*<h2[^>]*>(.*?)</h2>', blk, re.S)
        if not (iid and a):
            continue
        title = _strip(a.group(2))
        author = _strip((re.search(r'data-test-id="listing-author"[^>]*>(.*?)</p>', blk, re.S) or [None, ""])[1])
        desc = _strip((re.search(r'data-test-id="description-\d+"[^>]*>(.*?)</p>', blk, re.S) or [None, ""])[1])
        if not (artist_in(artist, title) or _author_match(artist, author) or artist_in(artist, desc[:600])):
            continue
        if not category_ok(category, title + " " + desc, patterns):
            continue
        cost = re.search(r'data-csa-c-purchase-currency="EUR" data-csa-c-cost="([\d.]+)"(?: data-csa-c-shipping-cost="([\d.]+)")?', blk)
        seller = _strip((re.search(r'data-test-id="seller-info">(.*?)<span', blk, re.S) or [None, ""])[1])
        loc = _strip((re.search(r'data-test-id="seller-info">.*?<span[^>]*aria-hidden="true">,\s*(?:<!-- -->)?(.*?)</span>', blk, re.S) or [None, ""])[1])
        # Sem vendedores da Alemanha, Bélgica e França (pedido do utilizador).
        if re.search(r"Alemania|Alemanha|Germany|B[ée]lgica|Belgium|Francia|Fran[çc]a|France", loc, re.I):
            continue
        img = re.search(r'<img[^>]*src="(https://pictures\.abebooks\.com/[^"]+)"', blk)
        ship = ("Portes: %s € (vendedor em %s)" % (cost.group(2), loc)) if cost and cost.group(2) else ("Vendedor em %s" % loc if loc else "")
        results.append(make_item(artist, source, title + (" — " + author if author else ""), urljoin(base, a.group(1)),
                                 float(cost.group(1)) if cost else None, img.group(1) if img else "", desc[:400],
                                 availability="À venda no IberLibro/AbeBooks", shipping=ship,
                                 listing_id=iid.group(1), location=loc))
    return results[:limit]


def search_blogger_shop(artist, category, limit, fetch, patterns, base, source):
    """Livraria feita num blogue Blogger (ex.: Eu Ando A Ler): cada livro é uma publicação
    com o preço em euros. Usa o feed JSON público com pesquisa (?q=)."""
    url = "%s/feeds/posts/default?alt=json&max-results=100&q=%s" % (base, quote('"%s"' % artist))
    feed = json.loads(fetch(url, 25).decode("utf-8", "replace")).get("feed") or {}
    results, seen = [], set()
    for e in feed.get("entry") or []:
        title = html.unescape((e.get("title") or {}).get("$t", "")).strip()
        body = (e.get("content") or e.get("summary") or {}).get("$t", "")
        text = _strip(body)
        link = next((l.get("href") for l in e.get("link") or [] if l.get("rel") == "alternate"), "")
        if not link or link in seen:
            continue
        seen.add(link)
        # Nome completo seguido (evita "José ... Editora Guimarães" a contar como José de Guimarães).
        if not artist_in(artist, title + " " + text[:1500]) or not category_ok(category, title + " " + text, patterns):
            continue
        if re.search(r"\b(vendid[oa]|esgotad[oa])\b", fold(title + " " + text[:300])):
            continue
        prices = re.findall(r"(\d{1,5}(?:\.\d{3})*,\d{2})\s*(?:€|eur)", text, re.I)
        price = float(prices[-1].replace(".", "").replace(",", ".")) if prices else None
        # A Eu Ando A Ler marca os livros indisponíveis com "#" no título e troca o preço por
        # "INDISPONÍVEL" ou "Para ser notificado(a)...". Com preço, só faltam alguns volumes.
        if price is None and (title.startswith("#") or
                              re.search(r"\bindisponivel\b|quando estiver disponivel", fold(text))):
            continue
        img = ((e.get("media$thumbnail") or {}).get("url") or "")
        img = re.sub(r"/s\d+(-c)?/", "/s600/", img)
        results.append(make_item(artist, source, title, link, price, img, text[:400],
                                 availability="À venda (encomenda por contacto com a livraria)",
                                 published=(e.get("published") or {}).get("$t", "")))
    return results[:limit]


_WOO_CATALOG = {}


def _woo_catalog(fetch, base, max_pages=300):
    """Descarrega uma vez por corrida o catálogo todo (só em stock) da Store API.
    Usado em lojas onde a pesquisa da API não funciona (ex.: Ecolivros)."""
    if base in _WOO_CATALOG:
        return _WOO_CATALOG[base]
    items = []
    for page in range(1, max_pages + 1):
        data = _get_json(fetch, f"{base}/wp-json/wc/store/v1/products?per_page=100&page={page}&stock_status=instock")
        if not isinstance(data, list) or not data:
            break
        items += data
        if len(data) < 100:
            break
    _WOO_CATALOG[base] = items
    print("Catálogo %s: %d produtos em stock" % (base, len(items)), flush=True)
    return items


def search_woo_catalog(artist, category, limit, fetch, patterns, base, source):
    base = base.rstrip("/")
    out, seen = [], set()
    for p in _woo_catalog(fetch, base):
        name = clean_text(p.get("name", ""))
        text = clean_text(name + " " + p.get("short_description", "") + " " + p.get("description", ""))
        link = p.get("permalink", "")
        if not link or link in seen or not artist_in(artist, text) or p.get("is_in_stock") is False:
            continue
        if p.get("is_purchasable") is False or re.match(r"\s*(vendid|esgotad|reservad)", name, re.I):
            continue
        pr = p.get("prices") or {}
        try:
            price = int(pr.get("price")) / (10 ** int(pr.get("currency_minor_unit", 2)))
        except (TypeError, ValueError):
            price = None
        if not price:  # 0 € = sem preço de venda (leilão ou indisponível)
            continue
        if not category_ok(category, text, patterns):
            continue
        seen.add(link)
        imgs = p.get("images") or []
        out.append(make_item(artist, source, name, link, price, imgs[0].get("src", "") if imgs else "",
                             text[:400], availability="Em stock em %s" % source,
                             shipping="Livraria em Portugal"))
    out.sort(key=lambda x: (x["price"] is None, x["price"] or 0))
    return out[:limit]


def _rss_price(text):
    m = re.findall(r"(\d{1,5}(?:[.,]\d{2})?)\s*(?:€|euros?)\b", text, re.I) or \
        re.findall(r"(?:pre[cç]o|valor)\s*:?\s*€?\s*(\d{1,5}(?:[.,]\d{2})?)", text, re.I)
    return float(m[-1].replace(".", "").replace(",", ".") if "," in m[-1] else m[-1]) if m else None


def search_wp_rss_shop(artist, category, limit, fetch, patterns, base, source, max_pages=15):
    """Livraria feita num blogue WordPress (ex.: 1870 Livros): cada livro é um artigo com o preço.
    Usa o feed RSS da pesquisa do blogue; se o preço não vier no feed, abre o artigo (máx. max_pages)."""
    import xml.etree.ElementTree as ET
    base = base.rstrip("/")
    raw = fetch("%s/?s=%s&feed=rss2" % (base, quote(artist)), 25)
    root = ET.fromstring(raw)
    ns = {"content": "http://purl.org/rss/1.0/modules/content/", "media": "http://search.yahoo.com/mrss/"}
    out, opened = [], 0
    for it in root.iter("item"):
        title = html.unescape((it.findtext("title") or "").strip())
        link = (it.findtext("link") or "").strip()
        body = it.findtext("content:encoded", default="", namespaces=ns) or it.findtext("description") or ""
        text = _strip(body)
        if not link or not artist_in(artist, title + " " + text[:2000]):
            continue
        if re.search(r"\b(vendid[oa]|esgotad[oa]|reservad[oa])\b", fold(title + " " + text[:400])):
            continue
        if not category_ok(category, title + " " + text, patterns):
            continue
        price = _rss_price(text)
        img = ""
        m = it.find("media:content", ns)
        if m is None:
            m = it.find("media:thumbnail", ns)
        if m is not None:
            img = m.get("url", "")
        if not img:
            mi = re.search(r'<img[^>]+src="([^"]+)"', body)
            img = mi.group(1) if mi else ""
        if price is None and opened < max_pages:
            opened += 1
            try:
                page = fetch(link, 20).decode("utf-8", "replace")
                art = page.split("entry-content", 1)[-1][:20000]
                if re.search(r"\b(vendid[oa]|esgotad[oa])\b", fold(_strip(art)[:600])):
                    continue
                price = _rss_price(_strip(art))
                if not img:
                    mi = re.search(r'property="og:image" content="([^"]+)"', page)
                    img = mi.group(1) if mi else ""
            except Exception:
                pass
        out.append(make_item(artist, source, title, link, price, img, text[:400],
                             availability="À venda (encomenda por contacto com a livraria)",
                             published=it.findtext("pubDate") or ""))
    return out[:limit]


# --------------------------------------------------------------------------
# Serigrafias e Afins (0.4.43): site Wix, uma página por artista. As obras não têm
# página própria: cada uma é um bloco de texto ("Técnica: … P.V.P.: …") com a imagem e a
# referência em blocos vizinhos. O que liga uns aos outros é a posição na página (CSS).
# --------------------------------------------------------------------------
SERIGRAFIAS_AFINS = "https://www.serigrafiaseafins.pt"
_SA_LABEL = re.compile(r"(T[ií]tulo|T[eé]cnicas?|Dimens(?:[aã]o|[oõ]es)|Edi[cç][aã]o|Ano|Cole[cç][aã]o|Refer[eê]ncia|"
                       r"P\.\s?V\.\s?P\.?(?:\s+(?:de cada|unit)[^:€\d]*)?)\s*(?:[:;]|(?<=P\.)(?=\s*\d))", re.I)
_SA_EACH = re.compile(r"P\.\s?V\.\s?P\.?\s+(?:de cada|unit)", re.I)  # um preço para cada uma de várias obras
_SA_COLUMN = 160  # px: a mesma coluna da página


class _WixParser(HTMLParser):
    """Blocos de texto e imagens de cada secção, com os contentores onde estão."""

    VOID = {"img", "br", "input", "meta", "link", "hr", "source", "area", "wbr", "col", "embed"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.sections, self.skip, self.current = [], [], 0, None

    def _path(self):
        return [i for _, i, _ in self.stack if i.startswith("comp-")]

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        if tag == "section":
            self.current = {"text": [], "img": []}
            self.sections.append(self.current)
        if tag == "img" and self.current:
            m = re.match(r"(https://static\.wixstatic\.com/media/[^/\s]+)", a.get("src") or a.get("srcset") or "")
            if m:
                self.current["img"].append((self._path(), m.group(1)))
        if tag in ("p", "br", "h1", "h2", "h3", "li"):
            self._add("\n")
        if tag in self.VOID:
            return
        block = None
        if a.get("data-testid") == "richTextElement" and self.current:
            block = [self._path() + [a.get("id") or ""], ""]
            self.current["text"].append(block)
        self.stack.append((tag, a.get("id") or "", block))

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
        if tag == "section":
            self.current = None  # o rodapé fica fora das secções
        for n in range(len(self.stack) - 1, -1, -1):
            if self.stack[n][0] == tag:
                del self.stack[n:]
                break

    def _add(self, data):
        for _, _, block in reversed(self.stack):
            if block is not None:
                block[1] += data
                return

    def handle_data(self, data):
        if not self.skip:
            self._add(data)


def _sa_fields(text):
    """{"técnica": …, "p.v.p.": …}; "" guarda o que vem antes da primeira etiqueta."""
    text = re.sub(r"[ \t\r\xa0\u200b]+", " ", text)
    marks = list(_SA_LABEL.finditer(text))
    out = {"": text[:marks[0].start()].strip() if marks else text.strip()}
    for m, nxt in zip(marks, marks[1:] + [None]):
        key = fold(m.group(1))[:4].replace(" ", "")
        out.setdefault(key, " ".join(text[m.end():nxt.start() if nxt else len(text)].split()).strip(" :"))
    return out


def _sa_match(works, others, shift=0):
    """{índice da obra: outro}. Obras e outros: (caminho, (x, linhas), valor). Na dúvida, nada.
    1.º o contentor mais próximo, se só tem uma obra e um outro; 2.º a mesma coluna, se tem tantos como obras."""
    out, used = {}, set()
    for n, (path, _, _) in enumerate(works):
        for box in reversed(path[:-1]):
            inside = [k for k, o in enumerate(others) if box in o[0]]
            if inside:
                if len(inside) == 1 and sum(box in w[0] for w in works) == 1:
                    out[n] = others[inside[0]][2]
                    used.add(inside[0])
                break
    columns = []
    for n in sorted((n for n in range(len(works)) if n not in out), key=lambda n: works[n][1][0]):
        x = works[n][1][0] + shift
        if columns and x - columns[-1][0] <= _SA_COLUMN:
            columns[-1][1].append(n)
        else:
            columns.append((x, [n], []))
    for k, (_, pos, value) in enumerate(others):
        near = min(columns, key=lambda c: abs(pos[0] - c[0]), default=None)
        if k not in used and near and abs(pos[0] - near[0]) <= _SA_COLUMN:
            near[2].append((pos[1], value))
    for _, ns, vals in columns:
        if len(ns) == len(vals):
            out.update(zip(sorted(ns, key=lambda n: works[n][1][1]), (v for _, v in sorted(vals, key=lambda v: v[0]))))
    return out


def parse_serigrafias_afins(raw):
    """Obras numa página de artista: id do bloco, campos, texto, imagem, referência e quantas partilham o texto."""
    css = {}
    for m in re.finditer(r'\[id="(comp-[^"]+)"\]\s*\{([^{}]*grid-area:\s*(\d+)[^{}]*)\}', raw):
        left = re.search(r"left:\s*(-?\d+)px", m.group(2))
        top = re.search(r"margin:\s*(-?\d+)px", m.group(2))
        css.setdefault(m.group(1), (int(left.group(1)) if left else 0, (int(m.group(3)), int(top.group(1)) if top else 0)))

    def pos(path):
        steps = [css[c] for c in path if c in css]
        return sum(x for x, _ in steps), [r for _, r in steps]

    def row(entry):  # linha dentro da secção
        rows = entry[1][1]
        return rows[1][0] if len(rows) > 1 else 0

    parser = _WixParser()
    parser.feed(raw)
    out, pending = [], []  # pending: secções anteriores só com imagens e referências
    for sec in parser.sections:
        works, refs, plain = [], [], []
        for path, text in sec["text"]:
            f = _sa_fields(text)
            if "p.v." in f or ("tecn" in f and "dime" in f):
                works.append((path, pos(path), {"id": path[-1], "fields": f, "text": text}))
            elif f.get("refe"):
                refs.append((path, pos(path), (path[-1], f["refe"])))
            elif text.strip() and len(f) == 1:
                plain.append((path, f[""].splitlines()[0]))
        imgs = [(path, pos(path), src) for path, src in sec["img"]]
        shared = next((w for w in works if _SA_EACH.search(w[2]["text"])), None)
        single = [w for w in works if w is not shared]
        by_img = _sa_match(single, imgs)
        if shared or not works:
            left = [i for i in imgs if i[2] not in by_img.values() and (not shared or row(i) <= row(shared))]
            mine = [r for r in refs if not shared or row(r) <= row(shared)]
            found = _sa_match(mine, left)
            group = [(r[2], found.get(n, "")) for n, r in enumerate(mine)]
            refs = [r for r in refs if r not in mine]
            pending = pending + group if group or shared else []
        if shared:
            for cid, ref, img in [(c, r, i) for (c, r), i in pending] or [(shared[2]["id"], "", "")]:
                out.append(dict(shared[2], id=cid, ref=ref, image=img, of=max(len(pending), 1)))
        if works:
            pending = []
        by_ref = _sa_match(single, refs, shift=-95)  # a referência está centrada debaixo da imagem
        for n, (path, _, w) in enumerate(single):
            if not w["fields"].get("titu") and "dime" not in w["fields"]:
                # Só o preço neste bloco: o nome está noutro bloco do mesmo contentor.
                for box in reversed(path[:-1]):
                    names = [t for p, t in plain if box in p]
                    if names:
                        w["fields"][""] = names[0]
                        break
            out.append(dict(w, image=by_img.get(n, ""), ref=w["fields"].get("refe") or (by_ref.get(n) or ("", ""))[1], of=1))
    return out


def search_serigrafias_afins(artist, category, limit, fetch, patterns):
    source, wanted = "Serigrafias e Afins", slugify(artist)
    raw = fetch(SERIGRAFIAS_AFINS + "/", 25).decode("utf-8", "replace")
    pages = sorted(set(re.findall(r'href="(' + re.escape(SERIGRAFIAS_AFINS) + r'/serigrafias-(?!artistas)([^"/?#]+))"', raw)))
    if not pages:
        raise RuntimeError("a lista de artistas do site mudou de formato")
    out = []
    for url, name in pages:
        name = slugify(unquote(name))
        if name != wanted and not name.endswith("-" + wanted):
            continue
        page = fetch(url, 25).decode("utf-8", "replace")
        works = parse_serigrafias_afins(page)
        if not works and re.search(r"P\.\s?V\.\s?P", page):
            raise RuntimeError("a página do artista mudou de formato")
        for w in works:
            f, text = w["fields"], " ".join(w["text"].split())
            if re.search(r"esgotad|vendid|indispon|reservad", text, re.I):
                continue
            tec = f.get("tecn", "")
            if not category_ok(category, tec + " " + text, patterns):
                continue
            before = " ".join(f[""].splitlines()[0].split()) if f[""] else ""
            name_ = f.get("titu") or (f"Colecção {f['cole'].strip(' .')}" if f.get("cole") else "")
            if w["of"] > 1 and "," in f.get("titu", ""):
                name_ = f"Uma de {w['of']}: {name_}"  # o site não diz qual é qual
            size = re.split(r"\.\s|\.$|\sEdi[cç]", f.get("dime", ""))[0]
            year = f.get("ano", "") if re.search(r"\d", f.get("ano", "")) else ""
            title = " · ".join(x for x in (name_ or (before if "|" not in before else ""), tec, size, year,
                                           before if "|" in before else "") if x)
            if not title:
                continue
            desc = " · ".join(x for x in (f"Edição: {f['edic']}" if f.get("edic") else "", f"P.V.P.: {f['p.v.']}" if f.get("p.v.") else "",
                                          f"Referência: {w['ref']}" if w["ref"] else "") if x)
            # "?obra=" distingue as obras (não têm página própria); "#" abre a página nessa obra.
            out.append(make_item(artist, source, title, f"{url}?obra={w['id']}#{w['id']}", parse_price(f.get("p.v.", "")),
                                 w["image"], desc, availability="Disponível no site da galeria", listing_id=w["ref"] or w["id"]))
    return out[:limit]
