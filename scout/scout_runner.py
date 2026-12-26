# -*- coding: utf-8 -*-
"""Executor automático da Caça à Arte Scout (GitHub Actions ou qualquer PC).

Pesquisa os artistas seguidos nas fontes com motor directo das três áreas
(Arte, Livros, Usados), junta com os resultados anteriores e grava
docs/data/resultados.json, que a app do iPhone/iPad lê.

- Anúncios novos ficam marcados (primeira vez vistos nesta execução).
- Anúncios que deixaram de aparecer numa fonte que respondeu bem são
  retirados (vendidos ou removidos); se a fonte falhou, mantêm-se.
- Alertas Telegram opcionais: variáveis TELEGRAM_TOKEN e TELEGRAM_CHAT_ID.

Uso:  python scout/scout_runner.py [--extra "Nome do Artista"] [--max-minutos 50]
"""
import argparse
import hashlib
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import Caca_Arte_Scout as app  # noqa: E402

DATA_DIR = ROOT / "docs" / "data"
RESULTS = DATA_DIR / "resultados.json"
EXTRA_ARTISTS = DATA_DIR / "artistas_extra.json"

# Só fontes com motor directo: os motores de pesquisa (Bing/DDG/Brave)
# bloqueiam pedidos automáticos e só gastariam tempo.
AREAS = {
    "Arte": ["Galeria São Mamede", "Underdogs Gallery", "Centro Português de Serigrafia",
             "Art4All", "Culturas Galeria", "TWOART Gallery", "Clube Rastro", "Galeria Nicolau Nasoni", "Galeria Sete", "Place des Arts"],
    # In7Artes retirada (01-12-2026): páginas de obras sem venda online nem
    # indicação de disponibilidade.
    # P55.art: a Cloudflare recusa servidores na nuvem (HTTP 403); a app lê a P55
    # directamente no iPhone/iPad. Galeria 111: sem loja e recusa o servidor.
    "Livros": ["Alfarrabista Manuel Ferreira", "Livraria Alfarrabista Liliana Queiroz", "Livraria Sá da Costa",
               "Esconderijo dos Livros", "Alfarrabista Caldeira", "Alfarrabista Terra Média", "Livraria Ler com Gosto",
               "Livraria Castro e Silva", "Livraria do Bairro", "Livraria Ultramarina", "Manuseado",
               "Livraria Candelabro", "Doutro Tempo", "Livraria Olisipo", "Khronos Bazaar",
               "In-Libris", "IberLibro / AbeBooks", "Eu Ando A Ler", "Ecolivros", "1870 Livros", "Mbooks"],
    "Usados": ["OLX", "CustoJusto", "Wallapop", "Vinted", "Marktplaats"],
}
# eBay só entra quando as chaves da API oficial estão configuradas (GitHub Secrets).
if os.environ.get("EBAY_APP_ID") and os.environ.get("EBAY_CERT_ID"):
    AREAS["Usados"].append("eBay")
    AREAS["Livros"].append("eBay Livros")  # só a categoria de livros do eBay
KEEP_FIELDS = ("artist", "title", "price", "price_text", "currency", "url", "image", "description",
               "source", "availability", "shipping", "listing_id", "published", "location")


import re  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from contextlib import contextmanager  # noqa: E402

# Só obras/livros que ainda se podem comprar (pedido do utilizador, 01-12-2026).
SOLD_TITLE = re.compile(
    r"\b(vendid[oa]s?|n[ãa]o dispon[ií]vel|indispon[ií]vel|reservad[oa]|sold(?: out)?|"
    r"out of stock|cole[cç]?[cç][ãa]o privada|private collection)\b", re.I)
SOLD_PAGE = re.compile(
    r'(schema\.org/(?:OutOfStock|SoldOut|Discontinued)|"availability"\s*:\s*"(?:https?://schema\.org/)?(?:OutOfStock|SoldOut)"'
    r'|class="[^"]*\bstock out-of-stock\b|product:availability"\s+content="(?:oos|out of stock)"'
    r'|<title>[^<]*\b(?:vendid[oa]|esgotad[oa]|sold)\b)', re.I)
# Fontes cuja lista de pesquisa não garante que o artigo ainda está à venda:
# confirma-se na própria ficha (no máximo uma vez por dia por artigo).
VERIFY_SOURCES = {
    "Livraria Sá da Costa", "Alfarrabista Manuel Ferreira", "Livraria Alfarrabista Liliana Queiroz",
    "Livraria do Bairro", "Culturas Galeria", "Galeria São Mamede", "Khronos Bazaar", "Livraria Olisipo",
    "Livraria Ler com Gosto", "Alfarrabista Terra Média", "Art4All", "Centro Português de Serigrafia",
    "TWOART Gallery", "Livraria Candelabro", "Alfarrabista Caldeira",
}
KEEP_FAILED_DAYS = 3
# Artistas pesquisados só em algumas secções (os restantes: em todas).
ARTIST_AREAS = {"Mário Cesariny": ("Livros", "Usados"), "José-Augusto França": ("Livros", "Usados")}


# --------------------------------------------------------------------------
# Tipo de obra (filtro "Tipo" na app) e Imprensa Nacional-Casa da Moeda (0.4.15)
# --------------------------------------------------------------------------
TIPOS = [
    ("Postal", r"\bpostais?\b|bilhetes? postais?|post ?cards?|carte postale|cartes postales|cartolina postal"),
    ("Escultura", r"escultura|sculpture|bronze|estatueta"),
    ("Cerâmica e azulejo", r"cer[aâ]mica|azulejo|fai[aâ]n[cç]a|porcelana|ceramic|painel de azulejo"),
    ("Serigrafia", r"serigraf|silk ?screen|screen ?print|serigraph"),
    ("Litografia", r"litograf|lithograph"),
    ("Gravura", r"gravura|[aá]gua[- ]forte|xilogravura|linogravura|calcogravura|etching|engraving|ponta[- ]seca|aquatinta"),
    ("Tapeçaria", r"tape[cç]aria|tapestry|arraiolos"),
    ("Reprodução ou cartaz", r"reprodu[cç]|fac[- ]?s[ií]mile|poster|cartaz|affiche|offset|gicl[eé]e|impress[aã]o digital|estampas?\b"),
    ("Livro ou catálogo", r"\blivros?\b|cat[aá]logo|monografia|\bedi[cç][aã]o\b|isbn|\bbook|\bp[aá]ginas\b|\bpp\.|brochado|encaderna|\bobra completa|revista|exemplar"),
    ("Pintura", r"pintura|[oó]leo|acr[ií]lico|guache|gouache|aguarela|watercolou?r|oil on|t[eé]cnica mista|mixed media|tinta sobre tela"),
    ("Desenho", r"desenho|drawing|grafite|carv[aã]o|tinta[- ]da[- ]china|l[aá]pis|pastel|sanguínea"),
    ("Fotografia", r"fotografia|photograph"),
]
TIPOS_RE = [(n, re.compile(rx, re.I)) for n, rx in TIPOS]


def tipo_of(it):
    text = " ".join(str(it.get(k) or "") for k in ("title", "description"))
    title = str(it.get("title") or "")
    found = ""
    for name, rx in TIPOS_RE:      # o título manda; a descrição só desempata
        if rx.search(title):
            found = name
            break
    if not found:
        for name, rx in TIPOS_RE:
            if rx.search(text[:500]):
                found = name
                break
    # A Imprensa Nacional imprime: "desenhos"/"pinturas" dela são reproduções, não originais.
    if found in ("Desenho", "Pintura") and INCM_RE.search(text):
        return "Reprodução ou cartaz"
    return found or ("Livro ou catálogo" if it.get("area") == "Livros" else "Outros")


INCM_RE = re.compile(r"imprensa\s+nacional|\bincm\b|\bi\.\s?n\.\s?c\.\s?m\b|casa\s+da\s+moeda", re.I)
INCM_COLLECTIONS_RE = re.compile(r"varia[cç][oõ]es\s+camonianas", re.I)
INCM_NO = re.compile(r"di[aá]rio da rep[uú]blica|\bc[oó]digo\b|legisla[cç]|\bdecreto|regulamento|\bimpresso|formul[aá]rio|"
                     r"\bmoedas\b|moeda (?:comemorativa|de \d|de cole|de prata|de ouro)|numism|cunhagem|\bproof\b|\bbnc\b|"
                     r"carteira (?:anual|de moedas)|\bselos?\b|filatel", re.I)
INCM_ART = re.compile(r"desenho|serigraf|litograf|gravura|reprodu|pintur|pintor|\barte\b|artista|aguarela|estampa|[aá]lbum|"
                      r"\bpasta\b|ilustra|azulejo|escultur|cat[aá]logo|exposi[cç]|camonian|fotograf|retrato|tapeçaria|"
                      r"museu|gulbenkian|modernis|surreal|desenhos", re.I)
INCM_QUERIES = ["Imprensa Nacional Casa da Moeda", "Imprensa Nacional", "INCM", "Variações Camonianas"]
# Pesquisas por técnica (as palavras podem aparecer por qualquer ordem no anúncio).
INCM_TECH_QUERIES = ["Imprensa Nacional serigrafia", "Casa da Moeda serigrafia", "INCM serigrafia",
                     "Imprensa Nacional litografia", "Casa da Moeda litografia", "Casa da Moeda gravura",
                     "Imprensa Nacional gravura", "INCM litografia"]
INCM_TECH_SOURCES = ["OLX", "CustoJusto", "Vinted", "Wallapop", "IberLibro / AbeBooks"]


def _all_words_in(query, text):
    from scout_engine.adapters import fold
    t = fold(text)
    return all(w in t for w in fold(query).split())
INCM_SOURCES = ["OLX", "CustoJusto", "Vinted", "Wallapop", "Livraria Castro e Silva", "Livraria Olisipo",
                "Livraria Ler com Gosto", "Livraria Candelabro", "In-Libris", "IberLibro / AbeBooks",
                "Alfarrabista Manuel Ferreira", "Livraria Alfarrabista Liliana Queiroz", "Livraria Sá da Costa",
                "Esconderijo dos Livros", "Manuseado", "Livraria Ultramarina", "Eu Ando A Ler", "Ecolivros", "1870 Livros", "Mbooks"]
KNOWN_ARTISTS = ["Almada Negreiros", "Vieira da Silva", "Amadeo de Souza-Cardoso", "Amadeo", "Malangatana", "Mário Eloy",
                 "Dominguez Alvarez", "Lima de Freitas", "Artur Bual", "Graça Morais", "Menez", "Jorge Barradas",
                 "Carlos Botelho", "Bernardo Marques", "Stuart Carvalhais", "Rafael Bordalo Pinheiro", "Columbano",
                 "Abel Manta", "Sarah Affonso", "Querubim Lapa", "Marcelino Vespeira", "Mário Cesariny", "Eduardo Nery",
                 "Júlio Pomar", "Rogério Ribeiro", "Manuel Lapa", "Mily Possoz", "Ofélia Marques", "Dórdio Gomes",
                 "Sá Nogueira", "Hogan", "Pedro Chorão", "Nikias Skapinakis", "António Dacosta", "Eduardo Viana",
                 "José Malhoa", "Silva Porto", "Henrique Pousão", "Roque Gameiro", "Alberto de Souza", "Mário Botas",
                 "Ângelo de Sousa", "Jorge Vieira", "Charrua", "Bartolomeu Cid dos Santos", "Fernando Lemos",
                 "Maria Keil", "Manuel Cabanas", "Fausto Sampaio", "Lagoa Henriques", "Siza Vieira",
                 "Teixeira Lopes", "Martins Correia", "Isabel Laginhart", "Jaime Isidoro", "Armando Alves"]


def is_incm(it, from_collection=False):
    text = " ".join(str(it.get(k) or "") for k in ("title", "description"))
    if INCM_NO.search(str(it.get("title") or "")):
        return False
    if not (INCM_RE.search(text) or (from_collection and INCM_COLLECTIONS_RE.search(text))):
        return False
    return bool(INCM_ART.search(text) or INCM_COLLECTIONS_RE.search(text) or detect_artist(text))


# Reproduções e edições especiais (0.4.31): pastas, portfólios, álbuns de estampas, reproduções,
# edições especiais/numeradas acompanhadas de serigrafia/gravura/litografia.
# Entram as dos artistas seguidos e as da Imprensa Nacional (de qualquer artista).
_TEC = r"(?:serigrafias?|gravuras?|litografias?|estampas?|reprodu[cç][oõ]es|desenhos|pranchas|aguarelas)"
REPRO_RE = re.compile(
    r"reprodu[cç]|fac[- ]?s[ií]mile|\bpastas?\b|portf[oó]lio|portfolio|"
    r"[aá]lbum (?:de|com) " + _TEC + r"|\bestampas?\b|\bestampes?\b|\boffset\b|gicl[eé]e|"
    r"edi[cç][aã]o (?:especial|limitada|numerada|de luxo|comemorativa|de arte|de bibli[oó]filo)|"
    r"tiragem (?:especial|limitada)|"
    r"(?:acompanhad[oa]s? de|com) (?:uma |duas |\d+ )?(?:serigrafia|gravura|litografia)|"
    r"\b\d{1,3}\s+" + _TEC + r"|\b(?:dois|duas|tr[eê]s|quatro|cinco|seis|sete|oito|nove|dez|doze|vinte)\s+" + _TEC + r"|"
    r"varia[cç][oõ]es\s+camonianas|\bcartaz(?:es)?\b|\bposters?\b|affiche", re.I)
REPRO_QUERIES = ["reproduções", "pasta"]
REPRO_SOURCES = ["OLX", "CustoJusto"]


def is_repro(it, followed):
    """Reprodução ou edição especial (botão "Reproduções" dos Usados): de um artista seguido
    ou da Imprensa Nacional. Só conta o que o próprio título (ou o início da descrição) diz."""
    title = str(it.get("title") or "")
    if it.get("incm"):
        return bool(REPRO_RE.search(title))
    if it.get("artist") not in followed or it.get("area") == "Arte":
        return False
    return bool(REPRO_RE.search(title))


# --------------------------------------------------------------------------
# Secções dos Usados (0.4.35): "Banda desenhada" e "Catálogos e exposições"
# --------------------------------------------------------------------------
# "BD" só em maiúsculas: "Bd." em alemão é volume. "Comics" só no plural: "comic" é também adjectivo.
BD_RE = re.compile(r"(?i:bandas?\s+desenhadas?|hist[oó]rias?\s+(?:aos|em)\s+quadr(?:ad)?inhos|hist[oó]rias\s+desenhadas|"
                   r"bandes?\s+dessin[eé]es?|\btebeos?\b|\bhistorietas?\b|novelas?\s+gr[aá]ficas?|graphic\s+novels?|"
                   r"\bcomics\b|\bcomic\s+(?:books?|strips?)\b)|\bB\.?D\b(?!\s*\.?\s*\d)")
# Livros procurados pelo título: BD, livros infantis e contos ilustrados pelos artistas seguidos.
# (artista, título como aparece no anúncio, o que mais o anúncio tem de dizer)
#   ""  = o título chega (só existe a edição com esse artista);
#   "*" = tem de dizer o artista (há edições com outros ilustradores).
BD_WORKS = [
    ("Júlio Resende", "Matulão e Matulinho", ""),
    ("Almada Negreiros", "Três Histórias Desenhadas", ""),
    ("Amadeo de Souza-Cardoso", "Amadeo", "Jorge Pinto"),  # biografia em BD, de Jorge Pinto e Eduardo Viana
    # Exemplos dados pelo dono (25-12-2026) e colecção "Olhar um Conto" (Quetzal), catálogo da BNP
    ("José de Guimarães", "Isto é que foi ser", ""),
    ("José de Guimarães", "O Circo Maravilhoso da Serpente Vermelha", ""),
    ("José de Guimarães", "Umas Botas de Sete Léguas", ""),
    ("José de Guimarães", "Nau Catrineta", "*"),
    ("José de Guimarães", "O Brincador", "*"),
    ("Paula Rego", "As Botas do Sargento", ""),
    ("Júlio Pomar", "A Menina que Roubava Gargalhadas", ""),
    # Vistos em anúncios reais que indicam o ilustrador
    ("Noronha da Costa", "A Menina do Mar", "*"),
    ("Júlio Pomar", "Bichos, Bichinhos e Bicharocos", "*"),
    ("Júlio Resende", "O Rapaz de Bronze", "*"),
    ("Júlio Resende", "A Noite de Natal", "*"),
    ("Júlio Resende", "Aquela Nuvem e Outras", "*"),
    ("Júlio Resende", "Fidalgo de Pernas Curtas", "*"),
    ("Júlio Resende", "O Rei Rique", "*"),
    ("Júlio Resende", "O Grande Feiticeiro Amarelo", ""),
    ("Júlio Resende", "O Ratinho Malaquias", "*"),
    ("Júlio Resende", "Primeiro Livro de Poesia", "*"),
    ("Júlio Resende", "A Estrela", "*"),
    ("Júlio Resende", "Bloco Operatório", "*"),  # pedido pelo dono; é também título de livros de enfermagem
    ("Amadeo de Souza-Cardoso", "Histórias em Ponto de Contar", ""),
    ("Amadeo de Souza-Cardoso", "São Julião Hospitaleiro", "*"),
    ("Paula Rego", "Nursery Rhymes", "*"),
    ("Paula Rego", "Peter Pan", "*"),
    ("Vieira da Silva", "Os Dois Esquimós", "*"),
    ("Vieira da Silva", "Vieira da Silva Desvenda um Mistério", ""),
    # Catálogo da BNP (José de Guimarães) e bibliografia da Fundação Júlio Pomar
    ("José de Guimarães", "Álbum de Família", "*"),
    ("José de Guimarães", "As Palavras da Tribo", "*"),
    ("Júlio Pomar", "O Cão que Comia a Chuva", ""),
    ("Júlio Pomar", "La Chasse au Snark", "*"),
    ("Paula Rego", "Barba Azul, Papão", "*"),
    # Livros para crianças sobre os artistas
    ("Paula Rego", "Virar o Medo ao Contrário", ""),
    ("Almada Negreiros", "Viva o Almada Pim", ""),
    ("Amadeo de Souza-Cardoso", "Violeta e Índigo Descobrem Amadeo", ""),
    ("Júlio Resende", "O Grande Pintor", "Conceição de Sousa Gomes"),
    ("Júlio Pomar", "Tesouros Poéticos da Literatura Portuguesa para Crianças", "*"),
    ("Júlio Pomar", "Primeiro Livro de Poesia", "*"),  # há anúncios que o dão como ilustrador
]
BD_TITLE_SOURCES = ["OLX", "CustoJusto", "Vinted", "Wallapop", "IberLibro / AbeBooks"]
# Livro para crianças, e não só a palavra "crianças" (há quadros de crianças).
KIDS_RE = re.compile(r"\binfantil\b|\binfantis\b|infanto|\bjuvenil\b|para (?:as )?criancas|para a infancia|dirigido a criancas|"
                     r"\bum conto\b|\bconto de\b|contos? ilustrad|plano nacional de leitura|"
                     r"children s (?:book|story|stories|storybook|literature)|children juveniles")
# Obras de arte, objectos e filmes com o nome de um desses livros.
BD_NOT_BOOK = re.compile(r"serigraf|litograf|\bgravura|[aá]gua[- ]?forte|etching|lithograph|\bprint\b|azulejo|faian[cç]a|"
                         r"exhibition catalog|marlborough|covilhete|caneca|\bprato\b|\bdvd\b|\bpostal|\bpostais|cartaz|\bposter", re.I)
BD_SOURCES = ["OLX", "CustoJusto", "Vinted", "IberLibro / AbeBooks"]
KIDS_NEAR = 250  # idem, entre "infantil"/"conto" e "ilustrado por <artista>"
COVER_ONLY = re.compile(r"\b(?:capa|cover) (?:ilustrada|illustrated)\b")  # só a capa é do artista
BD_NEAR = 150  # distância máxima (caracteres) entre o artista e "banda desenhada" na descrição
# "Galeria Municipal Artur Bual" é o local de muitas exposições (e do festival de BD da Amadora),
# não uma participação do artista.
VENUE = r"(?:edi[cç][oõ]es|editora|galeria|museu|biblioteca|escola|funda[cç][aã]o|casa|pr[eé]mio|rua|avenida|pra[cç]a|centro)\s+(?:municipal\s+|secund[aá]ria\s+|de\s+arte\s+)?"


def _artist_spots(artist, text):
    """Posições do nome do artista no texto, sem contar galerias, museus e ruas com o nome dele."""
    from scout_engine.adapters import fold
    name = fold(artist).replace("-", " ")
    flat = fold(text).replace("-", " ")
    flat = re.sub(fold(VENUE) + re.escape(name), lambda m: "#" * len(m.group(0)), flat)
    return [m.start() for m in re.finditer(re.escape(name), flat)]


def _plain(text):
    """Sem acentos, maiúsculas nem pontuação, para comparar títulos."""
    from scout_engine.adapters import fold
    return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", fold(text)).split()) + " "


def _illustrated_by(artist, text):
    """O texto diz que o artista ilustrou o livro, ou que o conto se inspira na obra dele."""
    name = _plain(artist).strip()
    t = _plain(text)
    return bool(re.search(r"\b(?:ilustra\w*|illustrat\w*|il|desenhos|inspirad[oa]\w*|inspired)(?: \w+){0,6} " + name + r"\b", t)
                or re.search(r"\b" + name + r"(?: \d+)* (?:ilustrador|illustrator|ilustracoes)\b", t))


def known_bd(artist, title, text=None):
    """Livro da lista BD_WORKS. text=None: o anúncio já veio de uma pesquisa que confirmou o artista."""
    t = _plain(title)
    for who, work, need in BD_WORKS:
        if who != artist or _plain(work) not in t:
            continue
        if not need or (need == "*" and (text is None or _artist_spots(artist, title + " " + text))) \
                or (need != "*" and _plain(need) in _plain(title + " " + (text or ""))):
            return True
    return False


def is_bd(it, followed, text=None):
    """Banda desenhada, livro infantil ou conto ilustrado ligado a um artista seguido
    (em qualquer área menos Arte). O dono inclui tudo isto em "banda desenhada" (25-12-2026)."""
    artist, title = it.get("artist"), str(it.get("title") or "")
    if artist not in followed or it.get("area") == "Arte" or BD_NOT_BOOK.search(title):
        return False
    desc = str(it.get("description") or "")
    if known_bd(artist, title, text):
        return True
    desc = desc if text is None else text
    full = title + " \n " + desc
    spots = _artist_spots(artist, full)
    if not spots:
        return False
    if BD_RE.search(title):
        return True
    if any(abs(m.start() - p) <= BD_NEAR for m in BD_RE.finditer(desc)
           for p in (x - len(title) - 3 for x in spots)):
        return True
    plain = _plain(full)
    # As duas indicações têm de estar perto uma da outra: em listas de vários livros e em
    # biografias do autor, "infantil" refere-se muitas vezes a outra obra.
    inside = COVER_ONLY.sub(" ", plain)
    # Se o texto cita um livro da lista que não é o do título (nem o título refere o artista), é a esse que as ilustrações se referem.
    other_work = not _artist_spots(artist, title) and any(who == artist and _plain(work) in plain for who, work, _ in BD_WORKS)
    if not other_work and any(_illustrated_by(artist, inside[max(0, m.start() - KIDS_NEAR):m.end() + KIDS_NEAR]) for m in KIDS_RE.finditer(inside)):
        return True
    # "Livro infantil ... sobre o pintor"
    return bool(re.search(r"\blivro (?:\w+ ){0,6}(?:infantil|para criancas|dirigido a criancas)\b", plain) and _artist_spots(artist, title))


CAT_RE = re.compile(r"cat[aá]log|exposi[cç]|exhibition|\bexpo\b|cartaz|cartel\b|\bposters?\b|p[oó]ster|affiche|convite|invita[cçt]|"
                    r"folheto|desdobr[aá]vel|brochura|\brevistas?\b|\bjornal\b|roteiro|monografia|retrospe[ct]", re.I)
CAT_NO = re.compile(r"camis(?:a|ola|eta)|t-?shirt|^\s*(?:foto|photo)\b|anuncio impreso|impresi[oó]n art[ií]stica|"
                    r"old photo|art print|augusto vieira da silva|galeria municipal artur bual", re.I)
CAT_QUERIES = ["catálogo", "exposição"]
CAT_SOURCES = ["OLX", "CustoJusto", "Vinted"]


def is_catalogo(it, followed):
    """Catálogos, cartazes, convites, revistas e livros ilustrados pelos artistas seguidos (só Usados)."""
    artist, title = it.get("artist"), str(it.get("title") or "")
    if artist not in followed or it.get("area") != "Usados":
        return False
    text = title + " " + str(it.get("description") or "")
    if CAT_NO.search(title) or (CAT_NO.search(text) and not _artist_spots(artist, title)):
        return False
    if CAT_RE.search(title):
        return True
    from scout_engine.adapters import fold
    name = re.escape(fold(artist).replace("-", " "))
    return bool(re.search(r"(?:ilustra\w*|desenhos|capa)(?:\s+\w+){0,2}\s+(?:de|do|da|por|pelo|pela)\s+(?:\w+\s+){0,2}" + name,
                          fold(text).replace("-", " ")))


def mark_sections(it, followed):
    """Marca o anúncio para as secções "Banda desenhada" (bd) e "Catálogos e exposições" (cat)."""
    if it.get("bd") or is_bd(it, followed):
        it["bd"] = True
    if not it.get("bd") and is_catalogo(it, followed):
        it["cat"] = True
    else:
        it.pop("cat", None)


@contextmanager
def open_search():
    """Enquanto durar, as fontes não filtram pelo nome do artista: quem chama decide o que fica.
    Cada resultado traz em "_full" a descrição completa (a guardada é cortada)."""
    from scout_engine import adapters as ad
    saved = ad.artist_in, getattr(app, "artist_in", None), ad.make_item

    def keep_full(artist, src, title, url, price=None, image="", description="", *a, **kw):
        item = saved[2](artist, src, title, url, price, image, description, *a, **kw)
        item["_full"] = ad.clean_text(description)
        return item

    try:
        ad.artist_in, ad.make_item = (lambda a, t: True), keep_full
        if saved[1] is not None:
            app.artist_in = ad.artist_in
        yield
    finally:
        ad.artist_in, ad.make_item = saved[0], saved[2]
        if saved[1] is not None:
            app.artist_in = saved[1]


def run_plan(plan, deadline):
    """Faz as pesquisas (artista, texto, fonte): fontes em paralelo, cada fonte uma pesquisa de cada vez.
    Devolve (artista, texto, fonte, resultados ou None, erro) para cada uma que chegou a correr."""
    by_source = {}
    for artist, query, source in plan:
        by_source.setdefault(source, []).append((artist, query))

    def work(source):
        out = []
        for artist, query in by_source[source]:
            if time.time() > deadline:
                break
            try:
                out.append((artist, query, source, app.search_one(source, query, "Todas", 200, []), None))
            except Exception as exc:  # noqa: BLE001
                out.append((artist, query, source, None, exc))
        return out

    if not by_source:
        return []
    with open_search(), ThreadPoolExecutor(len(by_source)) as ex:
        return [r for rows in ex.map(work, by_source) for r in rows]


def detect_artist(text, artists=()):
    from scout_engine.adapters import artist_in
    for a in list(artists) + KNOWN_ARTISTS:
        if len(a) > 6 and artist_in(a, text):
            return a
    return ""


# Luis Liberato é também um jogador de basebol: o eBay devolve centenas de cromos dele.
SPORT_CARD = re.compile(r"\btopps\b|\bbowman\b|\bpanini\b|baseball|b[eé]isbol|basebol|\bmlb\b|\brookie\b|\brefractor|"
                        r"\b(?:un)?graded\b|non grad[ée]e|\bpadres\b|\bmariners\b|\brainiers\b|game[- ]used|trading card", re.I)
HOMONYMS = {"Luís Liberato": SPORT_CARD}


def is_homonym(it):
    """Anúncio de outra pessoa com o mesmo nome de um artista seguido."""
    rx = HOMONYMS.get(it.get("artist"))
    return bool(rx and it.get("area") == "Usados" and rx.search(f"{it.get('title') or ''} {it.get('description') or ''}"))


def is_sold_text(it):
    return bool(SOLD_TITLE.search(" ".join(str(it.get(k) or "") for k in ("title", "availability"))))


def page_says_unavailable(url):
    """True = esgotado/vendido/removido; False = disponível; None = não deu para ver."""
    try:
        raw = app.get(url, 15).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        return True if re.search(r"HTTP (404|410)\b", msg) else None
    return bool(SOLD_PAGE.search(raw))


def verify_items(items, old_items, run_at, budget_s=420):
    started = time.time()
    todo = []
    for it in items:
        if it.get("source") not in VERIFY_SOURCES:
            continue
        prev = old_items.get(it["key"]) or {}
        chk = prev.get("checked_at", "")
        if chk and (datetime.fromisoformat(run_at) - datetime.fromisoformat(chk)).total_seconds() < 20 * 3600:
            it["checked_at"] = chk
            continue
        todo.append(it)
    gone = set()

    def work(it):
        if time.time() - started > budget_s:
            return it, None
        return it, page_says_unavailable(it["url"])

    with ThreadPoolExecutor(8) as ex:
        for it, res in ex.map(work, todo):
            if res is True:
                gone.add(it["key"])
            elif res is False:
                it["checked_at"] = run_at
    print(f"Fichas verificadas: {len(todo)}; indisponíveis retiradas: {len(gone)}")
    return [it for it in items if it["key"] not in gone], len(gone)


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def key_of(url):
    return hashlib.sha1(app.canonical_key(url or "").encode("utf-8")).hexdigest()[:16]


def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def no_engine_fallback(name, category, source, limit):
    # No servidor não se recorre aos motores de pesquisa (bloqueiam robôs).
    raise RuntimeError("motor directo falhou; sem recurso a motores de pesquisa no servidor")


def telegram(items):
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat and items):
        return 0
    sent = 0
    for it in items[:25]:
        text = f"🎨 Novo: {it['artist']}\n{it['title']}\n{it.get('price_text') or ''} · {it['source']}\n{it['url']}"
        data = urllib.parse.urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "false"}).encode()
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=15).read()
            sent += 1
        except Exception as exc:
            print("Telegram falhou:", type(exc).__name__)
            break
        time.sleep(0.5)
    if len(items) > 25:
        try:
            data = urllib.parse.urlencode({"chat_id": chat, "text": f"… e mais {len(items) - 25} novidades na app Caça à Arte."}).encode()
            urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=15).read()
        except Exception:
            pass
    return sent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--extra", default="", help="artista adicional a pesquisar (fica seguido)")
    ap.add_argument("--so-extra", action="store_true", help="pesquisar só o artista adicional")
    ap.add_argument("--max-minutos", type=float, default=50)
    args = ap.parse_args()

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    app.search_external = no_engine_fallback
    app.time.sleep = lambda s: None
    started = time.time()
    run_at = now_iso()

    extras = load_json(EXTRA_ARTISTS, [])
    import re as _re
    extra = " ".join(_re.sub(r"[^\w\s.'-]", " ", args.extra).split())[:60]
    if extra and extra.casefold() not in [a.casefold() for a in app.ARTISTS + extras]:
        extras.append(extra)
        EXTRA_ARTISTS.write_text(json.dumps(extras, ensure_ascii=False, indent=1), encoding="utf-8")
    artists = [extra] if (args.so_extra and extra) else app.ARTISTS + extras

    old = load_json(RESULTS, {})
    old_items = {it["key"]: it for it in old.get("items", [])}
    found, status = {}, []
    ok_pairs = set()
    for area, sources in AREAS.items():
        for source in sources:
            st = {"area": area, "source": source, "ok": 0, "failed": 0, "results": 0, "errors": []}
            for artist in artists:
                if area not in ARTIST_AREAS.get(artist, (area,)):
                    continue
                if time.time() - started > args.max_minutos * 60:
                    st["errors"].append("tempo máximo atingido")
                    break
                try:
                    rows = app.search_one(source, artist, "Todas", 60, [])
                except Exception as exc:
                    st["failed"] += 1
                    if len(st["errors"]) < 3:
                        st["errors"].append(f"{artist}: {type(exc).__name__}: {str(exc)[:160]}")
                    continue
                st["ok"] += 1
                ok_pairs.add((source, artist.casefold()))
                for r in rows:
                    if not r.get("url"):
                        continue
                    k = key_of(r["url"])
                    item = {f: r.get(f) for f in KEEP_FIELDS if r.get(f) not in (None, "")}
                    item.update(key=k, area=area, artist=artist)
                    if is_sold_text(item):
                        continue
                    found.setdefault(k, item)
                st["results"] += len(rows)
            status.append(st)
            print(f"{area:7} {source:40} ok={st['ok']:3} falhas={st['failed']:3} resultados={st['results']}")

    # Imprensa Nacional-Casa da Moeda: tudo o que seja arte impressa por eles, de qualquer artista.
    if not args.so_extra:
        st = {"area": "Usados", "source": "Imprensa Nacional (pesquisa)", "ok": 0, "failed": 0, "results": 0, "errors": []}
        from scout_engine import adapters as _ad
        plan = [(q, s) for q in INCM_QUERIES for s in INCM_SOURCES] + \
               [(q, s) for q in INCM_TECH_QUERIES for s in INCM_TECH_SOURCES]
        for query, source in plan:
                if time.time() - started > args.max_minutos * 60:
                    break
                tech = query in INCM_TECH_QUERIES
                orig = _ad.artist_in
                orig_app = getattr(app, "artist_in", None)
                try:
                    if tech:  # todas as palavras, por qualquer ordem
                        _ad.artist_in = _all_words_in
                        if hasattr(app, "artist_in"):
                            app.artist_in = _all_words_in
                    rows = app.search_one(source, query, "Todas", 60, [])
                except Exception as exc:
                    st["failed"] += 1
                    if len(st["errors"]) < 3:
                        st["errors"].append(f"{source}/{query}: {type(exc).__name__}: {str(exc)[:120]}")
                    continue
                finally:
                    _ad.artist_in = orig
                    if orig_app is not None:
                        app.artist_in = orig_app
                st["ok"] += 1
                ok_pairs.add((source, query.casefold()))
                for r in rows:
                    if not r.get("url"):
                        continue
                    k = key_of(r["url"])
                    item = {f: r.get(f) for f in KEEP_FIELDS if r.get(f) not in (None, "")}
                    if is_sold_text(item) or not is_incm(item, from_collection=INCM_COLLECTIONS_RE.search(query) is not None):
                        continue
                    text = " ".join(str(item.get(x) or "") for x in ("title", "description"))
                    item.update(key=k, area="Usados", query=query, incm=True,
                                artist=detect_artist(text, artists) or "Vários / outros")
                    if k in found:
                        found[k]["incm"] = True
                    else:
                        found[k] = item
                        st["results"] += 1
        status.append(st)
        print(f"Usados  Imprensa Nacional (pesquisa)             ok={st['ok']:3} falhas={st['failed']:3} resultados={st['results']}")

    # Reproduções: pesquisas extra "<artista> reproduções" / "<artista> pasta" nos Usados portugueses.
    if not args.so_extra:
        st = {"area": "Usados", "source": "Reproduções (pesquisa)", "ok": 0, "failed": 0, "results": 0, "errors": []}
        from scout_engine import adapters as _ad
        for artist in [a for a in artists if a in app.ARTISTS]:
            for word in REPRO_QUERIES:
                for source in REPRO_SOURCES:
                    if time.time() - started > args.max_minutos * 60:
                        break
                    query = f"{artist} {word}"
                    orig, orig_app = _ad.artist_in, getattr(app, "artist_in", None)
                    try:
                        _ad.artist_in = _all_words_in
                        if orig_app is not None:
                            app.artist_in = _all_words_in
                        rows = app.search_one(source, query, "Todas", 60, [])
                    except Exception as exc:
                        st["failed"] += 1
                        if len(st["errors"]) < 3:
                            st["errors"].append(f"{source}/{query}: {type(exc).__name__}: {str(exc)[:120]}")
                        continue
                    finally:
                        _ad.artist_in = orig
                        if orig_app is not None:
                            app.artist_in = orig_app
                    st["ok"] += 1
                    ok_pairs.add((source, query.casefold()))
                    for r in rows:
                        if not r.get("url"):
                            continue
                        k = key_of(r["url"])
                        item = {f: r.get(f) for f in KEEP_FIELDS if r.get(f) not in (None, "")}
                        item.update(key=k, area="Usados", query=query, artist=artist)
                        if is_sold_text(item) or not _ad.artist_in(artist, str(item.get("title", "")) + " " + str(item.get("description", ""))):
                            continue
                        if k not in found:
                            found[k] = item
                            st["results"] += 1
        status.append(st)
        print(f"Usados  Reproduções (pesquisa)                   ok={st['ok']:3} falhas={st['failed']:3} resultados={st['results']}")

    # Banda desenhada e catálogos: pesquisas próprias para cada artista seguido.
    if not args.so_extra:
        followed = set(app.ARTISTS)
        bd_plan = [(a, w if not need else f"{w} {a if need == '*' else need}", s)
                   for a, w, need in BD_WORKS for s in BD_TITLE_SOURCES] + \
                  [(a, f"{a} banda desenhada", s) for a in app.ARTISTS for s in BD_SOURCES] + \
                  [(a, f"{a} {w}", s) for a in app.ARTISTS for w in ("ilustrações", "infantil") for s in ("OLX", "CustoJusto")]
        cat_plan = [(a, f"{a} {w}", s) for a in app.ARTISTS for w in CAT_QUERIES for s in CAT_SOURCES]
        for label, plan, area_of, wanted in (
                ("Banda desenhada (pesquisa)", bd_plan, lambda s: "Usados" if s in AREAS["Usados"] else "Livros",
                 lambda it, full: is_bd(it, followed, full)),
                ("Catálogos (pesquisa)", cat_plan, lambda s: "Usados",
                 lambda it, full: bool(_artist_spots(it["artist"], it["title"] + " " + full)) and is_catalogo(it, followed))):
            st = {"area": "Usados", "source": label, "ok": 0, "failed": 0, "results": 0, "errors": []}
            done = run_plan(plan, started + args.max_minutos * 60)
            if len(done) < len(plan):
                st["errors"].append(f"tempo máximo atingido: {len(plan) - len(done)} pesquisas por fazer")
            for artist, query, source, rows, exc in done:
                if exc is not None:
                    st["failed"] += 1
                    if len(st["errors"]) < 3:
                        st["errors"].append(f"{source}/{query}: {type(exc).__name__}: {str(exc)[:120]}")
                    continue
                st["ok"] += 1
                ok_pairs.add((source, query.casefold()))
                for r in rows:
                    if not r.get("url"):
                        continue
                    k = key_of(r["url"])
                    item = {f: r.get(f) for f in KEEP_FIELDS if r.get(f) not in (None, "")}
                    item.update(key=k, area=area_of(source), query=query, artist=artist)
                    full = r.get("_full") or ""
                    if is_sold_text(item) or not wanted(item, full):
                        continue
                    if label.startswith("Banda"):  # a descrição guardada é cortada: fica já decidido
                        found.setdefault(k, item)["bd"] = True
                        st["results"] += 1
                    elif k not in found:
                        found[k] = item
                        st["results"] += 1
            status.append(st)
            print(f"Usados  {label:40} ok={st['ok']:3} falhas={st['failed']:3} resultados={st['results']}")

    found = {k: it for k, it in found.items() if not is_homonym(it)}
    old_items = {k: it for k, it in old_items.items() if not is_homonym(it)}
    items, new_items = [], []
    for k, it in found.items():
        prev = old_items.get(k)
        it["first_seen"] = prev.get("first_seen", run_at) if prev else run_at
        it["last_seen"] = run_at
        if prev and prev.get("price") not in (None, it.get("price")) and it.get("price") is not None:
            it["previous_price"] = prev["price"]
        if not prev:
            new_items.append(it)
        items.append(it)
    kept = 0
    active_sources = {s for srcs in AREAS.values() for s in srcs}
    for k, prev in old_items.items():
        if k in found:
            continue
        # Fonte retirada das pesquisas: os anúncios dela saem da app.
        if prev.get("source") not in active_sources:
            continue
        # A fonte não respondeu para este artista: manter o anúncio anterior,
        # mas só se foi visto nos últimos dias e não diz que está vendido.
        if (prev.get("source"), str(prev.get("query") or prev.get("artist", "")).casefold()) not in ok_pairs:
            try:
                age = (datetime.fromisoformat(run_at) - datetime.fromisoformat(prev.get("last_seen", run_at))).days
            except ValueError:
                age = 0
            if age <= KEEP_FAILED_DAYS and not is_sold_text(prev):
                items.append(prev)
                kept += 1

    items, removed_unavailable = verify_items(items, old_items, run_at)
    for it in items:
        it["tipo"] = tipo_of(it)
        if it.get("incm") or is_incm(it):
            it["incm"] = True
        if is_repro(it, set(app.ARTISTS)):
            it["repro"] = True
        else:
            it.pop("repro", None)
        mark_sections(it, set(app.ARTISTS))

    items.sort(key=lambda x: (x.get("first_seen", ""), x.get("price") or 0), reverse=True)
    out = {
        "app": "Caça à Arte Scout", "version": app.VERSION, "updated": run_at,
        "duration_s": round(time.time() - started), "artists": app.ARTISTS + extras,
        "new_count": len(new_items), "removed_unavailable": removed_unavailable, "status": status, "items": items,
    }
    RESULTS.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"\n{len(items)} anúncios ({len(new_items)} novos, {kept} mantidos de fontes que falharam) em {out['duration_s']} s")
    first_run = not old_items
    sent = 0 if first_run else telegram(new_items)  # na 1.ª execução não inunda o Telegram
    if sent:
        print("Alertas Telegram enviados:", sent)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"## Caça à Arte Scout\n{len(items)} anúncios, {len(new_items)} novos.\n\n| Área | Fonte | OK | Falhas | Resultados |\n|---|---|---|---|---|\n")
            for st in status:
                f.write(f"| {st['area']} | {st['source']} | {st['ok']} | {st['failed']} | {st['results']} |\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
