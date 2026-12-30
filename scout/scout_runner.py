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

_pause = time.sleep  # o main() anula time.sleep

DATA_DIR = ROOT / "docs" / "data"
RESULTS = DATA_DIR / "resultados.json"
EXTRA_ARTISTS = DATA_DIR / "artistas_extra.json"

# Só fontes com motor directo: os motores de pesquisa (Bing/DDG/Brave)
# bloqueiam pedidos automáticos e só gastariam tempo.
AREAS = {
    "Arte": ["Galeria São Mamede", "Underdogs Gallery", "Centro Português de Serigrafia",
             "Art4All", "Culturas Galeria", "TWOART Gallery", "Clube Rastro", "Galeria Nicolau Nasoni", "Galeria Sete", "Place des Arts",
             "Serigrafias e Afins"],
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


# --------------------------------------------------------------------------
# Secção "Autografados" (0.4.40): livros de arte e de artista, pósteres e reproduções
# assinados pelos artistas seguidos, e livros assinados por escritores portugueses.
# --------------------------------------------------------------------------
# Os escritores só existem nesta secção: os anúncios deles têm a área "Autografados"
# e não aparecem nas listas gerais. Para juntar um escritor, basta pô-lo aqui.
WRITERS = [
    "José Saramago", "Sophia de Mello Breyner", "Miguel Torga", "Eugénio de Andrade", "Herberto Helder",
    "António Lobo Antunes", "Agustina Bessa-Luís", "Vergílio Ferreira", "José Cardoso Pires", "Natália Correia",
    "Jorge de Sena", "Lídia Jorge", "Aquilino Ribeiro", "Ferreira de Castro", "José Régio", "Alves Redol",
    "Fernando Namora", "Manuel da Fonseca", "David Mourão-Ferreira", "Alexandre O'Neill", "Ary dos Santos",
    "Ruy Belo", "António Ramos Rosa", "Manuel Alegre", "Maria Teresa Horta", "Maria Velho da Costa",
    "Maria Judite de Carvalho", "Urbano Tavares Rodrigues", "Luiz Pacheco", "António Gedeão", "Nuno Júdice",
    "Mário de Carvalho", "Teolinda Gersão", "Gonçalo M. Tavares", "Valter Hugo Mãe", "José Luís Peixoto",
]
AUT_AREA = "Autografados"
AUT_AUTHORS = {"Mário Cesariny", "José-Augusto França", "Cruzeiro Seixas", "Almada Negreiros"}  # artistas que também escrevem
AUT_WOMEN = {"Sophia de Mello Breyner", "Agustina Bessa-Luís", "Natália Correia", "Lídia Jorge", "Maria Teresa Horta",
             "Maria Velho da Costa", "Maria Judite de Carvalho", "Teolinda Gersão", "Paula Rego", "Vieira da Silva",
             "Sofia Areal", "Luzia Lage", "Kiki Lima", "Cristina Troufa"}
# Tudo o que fala de assinaturas sem ser um autógrafo (texto já sem acentos nem pontuação).
AUT_NOT = re.compile(
    r"\bverso de autografia\b|\bautografia e outros\b|\bautografias?\b|"
    r"\bassinaturas? (?:\w+ )?(?:de )?(?:posse|propriedade|propietario|anterior|antig[ao]|do anterior|do antigo)\b|"
    r"\b(?:sem|nao tem|nem) (?:\w+ ){0,3}(?:assinad[oa]s?|assinaturas?|autografad[oa]s?|autografos?|dedicatorias?|rubricad[oa]s?)\b|"
    r"\bnao (?:esta |e |se encontra )?(?:assinad[oa]|autografad[oa])\b|\bunsigned\b|\bnot signed\b|\bsin firmar\b|"
    r"\b(?:assinad[oa]s?|assinatura|signed|firmad[oa]) (?:\w+ ){0,2}?(?:por impressao|impress[ao]|na chapa|na pedra|na matriz|in (?:the )?plate|en plancha)\b|"
    r"\bfac ?simil\w*(?: \w+){0,4} (?:autografo|assinatura|assinado|manuscrito)\w*|"
    r"\b(?:autografo|assinatura|dedicatoria) (?:em )?(?:fac ?simil\w*|impress[ao])\b|"
    r"\b(?:tem|com) (?:uma )?dedicatoria (?:particular|pessoal|de oferta|de posse|de anterior|do anterior|entre)\b|"
    r"\bdedicatoria (?:particular|de oferta|de posse|de familia|nao do autor|que nao e do autor)\b|"
    r"\bdedicatorias? (?:\w+ ){0,2}?d[oa] (?:filh[oa]|viuva|mulher|irm[ao]|net[oa]|familia|editor|editora|tradutora?|prefaciadora?|ilustradora?)\b|"
    r"\b(?:marca|rubrica|assinatura) de posse(?: autograf\w+)?\b|\bassinaturas? (?:\w+ )?carimbo\b|\bcapa (?:\w+ )?assinada\b|"
    r"\b(?:(?:ensaio|cronica) (?:\w+ ){0,4}?assinad[oa]|desenhos (?:\w+ ){0,4}?assinados|ilustracoes (?:\w+ ){0,4}?assinadas)\b|"
    r"\b(?:contrato|acordo|tratado|artigos?|textos?|prefacio) assinad[oa]s?\b|\bcartas? autografas?\b(?= de outr)")
_ROLE = r"(?:autor|autora|artista|pintor|pintora|poeta|escritor|escritora|mestre|author|artist)"
# Diz que foi autografado. "Dedicatória" ou "assinado" sozinhos podem ser de quem ofereceu o livro.
AUT_YES = re.compile(
    r"\bautografad[oa]s?\b|\bautographed\b|\bsigned\b|\bautografo (?:d[oa] )?(?:propri[oa] )?" + _ROLE + r"\b|"
    r"\bdedicatorias? (?:\w+ ){0,3}?(?:autografa|d[oa] (?:propri[oa] )?" + _ROLE + r")\b|"
    r"\b(?:assinad[oa]s?|rubricad[oa]s?|firmad[oa]s?) (?:\w+ ){0,5}?(?:pel[oa]|d[oa]|por el|por la|by the) (?:mao d[oa] )?(?:propri[oa] )?" + _ROLE + r"\b|"
    r"\b(?:assinad[oa]s?|firmad[oa]s?) (?:e \w+ )?a mao\b|"
    r"\binscribed (?:and signed|by the (?:author|artist))\b|\bassinatura (?:autografa|d[oa] " + _ROLE + r")\b|"
    r"\b(?:numerad[oa]s?|limitada|numbered) (?:e )?(?:assinad[oa]s?|signed)\b|\bassinad[oa]s? e numerad[oa]s?\b")
AUT_WORD = r"(?:autografad[oa]s?|autografo|assinad[oa]s?|signed|firmad[oa]s?|rubricad[oa]s?|dedicatoria|assinatura)"
# Pormenores que tornam a indicação verificável; "autografado" sem mais nada fica à parte.
AUT_DETAIL = [
    ("dedicatória manuscrita", re.compile(r"\bdedicatorias?\b|\bdedicad[oa] e (?:autografad|assinad)[oa]|\binscribed\b|\bsigned and dedicated\b")),
    ("assinado à mão", re.compile(r"\b(?:assinad|autografad)[oa]s? (?:\w+ ){0,3}?a (?:mao|lapis|caneta|tinta)\b|\bpel[oa] (?:propri[oa] )?(?:mao|punho)\b|\bhand ?signed\b")),
    ("edição numerada e assinada", re.compile(r"\bnumerad[oa]s?\b|\bnumbered\b|\blimited edition\b|\bedicao limitada\b|\btiragem\b|\bexemplar n\b|\blettered copies\b")),
]
AUT_HAND = re.compile(r"\ba mao\b|\ba lapis\b|\ba caneta\b|\bpunho\b|\bmao d[oa]\b|\bautografad[oa]\b|\bdedicatoria\b|\bhand ?signed\b|\bautographed\b")
# Ano da morte: um livro editado depois não pode ter sido assinado pelo autor.
DIED = {
    "Cruzeiro Seixas": 2020, "Noronha da Costa": 2020, "Manuel Cargaleiro": 2024, "Paula Rego": 2022, "Nadir Afonso": 2013,
    "Júlio Pomar": 2018, "Júlio Resende": 2011, "João Cutileiro": 2021, "Mário Cesariny": 2006, "Artur Bual": 1999,
    "Amadeo de Souza-Cardoso": 1918, "Almada Negreiros": 1970, "Vieira da Silva": 1992, "José-Augusto França": 2021,
    "José Saramago": 2010, "Sophia de Mello Breyner": 2004, "Miguel Torga": 1995, "Eugénio de Andrade": 2005,
    "Herberto Helder": 2015, "Agustina Bessa-Luís": 2019, "Vergílio Ferreira": 1996, "José Cardoso Pires": 1998,
    "Natália Correia": 1993, "Jorge de Sena": 1978, "Aquilino Ribeiro": 1963, "Ferreira de Castro": 1974, "José Régio": 1969,
    "Alves Redol": 1969, "Fernando Namora": 1989, "Manuel da Fonseca": 1993, "David Mourão-Ferreira": 1996,
    "Alexandre O'Neill": 1986, "Ary dos Santos": 1984, "Ruy Belo": 1978, "António Ramos Rosa": 2013,
    "Maria Velho da Costa": 2020, "Maria Judite de Carvalho": 1998, "Urbano Tavares Rodrigues": 2013, "Luiz Pacheco": 2008,
    "António Gedeão": 1997, "Nuno Júdice": 2024,
}
# Apelidos que chegam para identificar a pessoa no título.
AUT_ALIAS = {"Manuel Cargaleiro": "Cargaleiro", "José Saramago": "Saramago", "Mário Cesariny": "Cesariny",
             "Amadeo de Souza-Cardoso": "Amadeo Souza Cardoso"}
# Outras pessoas com o mesmo apelido: nomes próprios que podem vir antes do nome procurado.
AUT_GIVEN = {"Vieira da Silva": {"helena", "elena"}, "Noronha da Costa": {"luis"}, "Almada Negreiros": {"jose"}}
# Livros sobre a pessoa: "dedicatória do autor" é de quem o escreveu.
AUT_ABOUT = r"(?:\bsr|\bsenhor|\bsobre|\bhomenagem a|\btributo a|\bvida e obra|\bretrato|\bbiografia|\bcartas a) (?:\w+ ){0,2}?"
AUT_LOT = re.compile(r"\bsaldos?\b|\bfeira\b|\bdesde \d|\be (?:muitos )?outros\b|\boutros livros\b|\bvarios livros\b|\blow cost\b|\blote\b")
AUT_BOOK = re.compile(r"\blivros?\b|\bbooks?\b|\blibros?\b|\bcatalog\w*|\bmonografia|\bedicao\b|\bedition\b|\bed\b|\bpaginas\b|\bpp\b|"
                      r"\bpags?\b|\beditora\b|\bexemplar\b|\bhardback\b|\bhardcover\b|\bpaperback\b|\brevista\b|\bpoemas?\b|\bpoesia\b|\balbum\b")
AUT_STRONG = re.compile(r"\blivros?\b|\bcatalogos?\b|\bcartaz(?:es)?\b|\bposters?\b|\bexemplar\b|\bbooks?\b")
AUT_PRINT = re.compile(r"\bposters?\b|\bcartaz(?:es)?\b|\bcartel\b|\baffiche\b|\breproduc\w+|\boffset\b|\bgiclee\b|\bfac ?simile\b|\bestampas?\b|\bpostal\b|\bpostais\b")
# Obras originais e objectos: não são livros, pósteres nem reproduções.
AUT_ART = re.compile(r"\bserigraf\w*|\blitograf\w*|\blitogravura|\blithograph\w*|\bgravuras?\b|\bagua forte|\bponta seca|\betching\b|\bscreen ?print|"
                     r"\bpinturas?\b|\bquadros?\b|\boleo\b|\bacrilico\b|\baguarela\b|\btecnica mista|\bguache|\bdesenhos? origina\w+|\bpastel\b|"
                     r"\bescultura|\bazulejos?\b|\bceramica|\bprato\b|\bjarras?\b|\btapecaria|\bheliogra\w+")
AUT_OBJECT = re.compile(r"\bfutbol\b|\bfutebol\b|\bfootball\b|\bcamisola|\bcamiseta|\bjersey\b|\bbalon\b|\bbola\b|\bmoedas?\b|\bmedalha|\bselos?\b|"
                        r"\bcromos?\b|\btrading card|\bvinil\b|\blp\b|\bcd\b|\bdvd\b|\bcaneca\b|\borlando pride\b|\bphotograph\b|\bfotografia assinada\b|^ escultura de\b|\bbusto\b")
_AUT_PUB = {"assirio", "dom", "editorial", "edicao", "edicoes", "editora", "livro", "livros", "circulo", "porto", "relogio", "autor", "autora",
            "poeta", "artista", "pintor", "pintora", "escritor", "escritora", "mestre", "janeiro", "fevereiro", "marco", "abril", "maio", "junho",
            "julho", "agosto", "setembro", "outubro", "novembro", "dezembro", "em", "bom", "estado", "capas", "caoa", "prefacio", "coleccao", "colecao", "contos", "romance", "desenhos", "publicacoes", "ilustracoes", "entrego", "portes",
            "primeira", "raro", "muito", "bom", "como", "novo", "com", "capa", "lisboa", "coimbra", "imprensa", "titulo", "bertrand", "caminho"}
AUT_QUERIES = {"OLX": ("autografado", "dedicatória autor", "assinado"), "CustoJusto": ("autografado", "dedicatória"),
               "Vinted": ("autografado",), "IberLibro / AbeBooks": ("autografado", "dedicatória", "signed")}
# Pósteres e reproduções: só faz sentido procurar nos artistas.
AUT_ARTIST_QUERIES = {"OLX": ("cartaz assinado", "poster assinado", "catálogo assinado"), "CustoJusto": ("cartaz assinado",)}
# Livrarias: procura-se o nome e fica só o que a ficha completa diz estar autografado.
AUT_SHOPS = ["Eu Ando A Ler", "In-Libris", "Livraria Castro e Silva", "Livraria do Bairro", "Livraria Candelabro",
             "Manuseado", "Livraria Ultramarina", "Esconderijo dos Livros", "Ecolivros", "Livraria Olisipo"]


def _name_spots(name, plain):
    """Posições do nome no texto simplificado, também na ordem dos catálogos ("SARAMAGO, José")."""
    w = _plain(name).split()
    forms = {" ".join(w[i:] + w[:i]) for i in range(len(w))}
    return [(m.start(), m.end()) for f in forms for m in re.finditer(r"\b" + re.escape(f) + r"\b", plain)]


def _other_signer(name, text):
    """O texto diz que quem assinou foi outra pessoa."""
    last = _plain(name).split()[-1]
    cap = r"(?:[A-ZÀ-Ý]\.|[A-ZÀ-Ý][\wÀ-ÿ'’-]*)"
    signer = re.compile(r"(?i:\b(?:autografad[oa]s?|assinad[oa]s?|rubricad[oa]s?|dedicat[oó]rias?(?: aut[oó]grafas?| manuscritas?| assinadas?)*|signed|inscribed)"
                        r"(?:\s+e\s+(?:numerad|datad|dedicad|assinad)[oa]s?)?)\s+"
                        r"(?P<by>(?i:por|pel[oa]|d[eoa]|by)\s+)?(?P<role>(?i:" + _ROLE + r"|editor[a]?|ilustradora?)\s+)?"
                        r"(?P<who>" + cap + r"(?:\s+(?:(?:d[aeo]s?|e)\s+)?" + cap + r")*)")
    others = own = False
    for m in signer.finditer(text):
        words = _plain(m.group("who")).split()
        if last in words:  # "Mécia de Sena" não é Jorge de Sena
            before = [w for w in words[:words.index(last)] if w not in ("de", "da", "do", "dos")]
            if before and before[-1] not in _plain(name).split():
                others = True
            else:
                own = True
        elif re.match(r"(?i)autora?\b", m.group("role") or "") and len(words) < 2:
            continue  # "assinada pela autora Navegações": vem a seguir o título
        elif words[0] in _AUT_PUB or (not m.group("by") and set(words) & _AUT_PUB) or (not m.group("by") and (len(words) < 2 or re.match(r"(?i)signed|inscribed", m.group(0)))) \
                or (m.group("by") and len(words) < 2 and not m.group("role") and not re.match(r"(?i)dedicat", m.group(0))):
            continue
        else:
            others = True
    return others and not own


def _namesake(name, text):
    """Outra pessoa com o mesmo apelido ("Marta Vieira da Silva", "Marcus de Noronha da Costa")."""
    ok = AUT_GIVEN.get(name)
    if ok is None:
        return " isabel ary dos santos " in _plain(text) and name == "Ary dos Santos"
    before = re.findall(r"([A-ZÀ-Ý][a-zà-ÿ]+)\s+(?:d[ae]\s+)?" + r"\s+".join(map(re.escape, name.split())) + r"\b", text)
    skip = ok | {"livro", "catalogo", "cartaz", "poster", "artista", "artist", "pintora", "pintor", "sobre", "exposicao", "de", "da", "desenhos", "ilustracoes"}
    return any(_plain(w).strip() not in skip for w in before) or bool(re.search(r"\bmarcus\b|\bmaria jose de almada\b|\bmarta\b", _plain(text)))


def _too_late(name, title, desc):
    """Livro editado depois da morte de quem o teria assinado."""
    died = DIED.get(name)
    if not died:
        return False
    def years(t):
        t = re.sub(r"\(?\b1[89]\d\d\s*[-–/]\s*(?:19|20)\d\d\b\)?", " ", t)  # datas de nascimento e morte
        return [int(y) for y in re.findall(r"(?<![\d.,])(1[89]\d\d|20[0-3]\d)(?![\d.,]*\d)", t)]
    ys = years(title) or years(desc)
    return bool(ys) and min(ys) > died


def aut_info(it, followed, text=None):
    """Livro, póster ou reprodução autografado pelo próprio artista ou escritor, segundo o anúncio.
    Devolve None, ou (nível, indicação): 2 = o anúncio dá pormenores que se podem verificar ou é
    de uma livraria; 1 = só diz "autografado". Nunca é uma autenticação da assinatura.
    Na dúvida sobre quem assinou, o anúncio fica de fora."""
    name, title = it.get("artist"), str(it.get("title") or "")
    writer = name in WRITERS
    if it.get("area") == "Arte" or not (writer or name in followed):
        return None
    desc = str(it.get("description") or "") if text is None else text
    raw = title + " | " + desc
    t, d = _plain(title), _plain(desc)
    shop = it.get("source") not in ("OLX", "CustoJusto", "Vinted", "Wallapop", "Marktplaats", "eBay", "eBay Livros") and it.get("area") != "Usados"
    is_book, is_print = bool(AUT_BOOK.search(t)), bool(AUT_PRINT.search(t))
    if AUT_OBJECT.search(t) or (AUT_ART.search(t) and not (is_book or is_print or shop)):
        return None
    if not (writer or is_book or is_print or it.get("area") == "Livros"):
        book, art = AUT_STRONG.search(d), AUT_ART.search(d)
        if not book or (art and art.start() < book.start()):
            return None
    # Frase a frase ("#" separa-as): "Dedicatória autógrafa. Capa de Fulano" não quer dizer que Fulano assinou.
    phrases = re.split(r"(?:(?<=\w{3})|(?<=\s))[.;]\s+(?=[A-ZÀ-Ý])|\s\|\s", raw)
    t, clean = AUT_NOT.sub(" # ", t), " # ".join(AUT_NOT.sub(" # ", _plain(x)) for x in phrases)
    names = [name] + ([AUT_ALIAS[name]] if name in AUT_ALIAS else [])
    who = r"(?:" + "|".join(re.escape(_plain(n).strip()) for n in names) + r")"
    # Assinado / dedicatória "por <nome>"
    gap = r"(?:(?:e|com|uma|a|mao|original|extensa|manuscrita|autografa|autografo|assinatura|dedicatoria|propri[oa]|punho|pel[oa]|d[oa]|" \
          r"(?:assinad|numerad|datad|dedicad|autografad|rubricad)[oa]s?) ){0,6}?"
    named = re.search(AUT_WORD + " " + gap + r"(?:por|pel[oa]|d[eoa]|by) (?:(?:propri[oa]|grande|organizadora?|tradutora?|" + _ROLE[3:-1] + r") ){0,3}" + who + r"\b", clean)
    if not (named or AUT_YES.search(clean)):
        return None
    # "da autora" num livro de um homem (ou o contrário): assinou outra pessoa.
    wrong = r"(?:pelo|do) (?:propri[oa] )?(?:autor|artista|pintor|escritor)" if name in AUT_WOMEN else r"(?:pela|da) (?:propri[oa] )?(?:autora|artista|pintora|escritora)"
    if name not in AUT_WOMEN:
        wrong = wrong.replace("|artista", "")  # "da artista" num livro sobre dois artistas não chega para excluir
    if re.search(AUT_WORD + r" (?:\w+ ){0,3}?" + wrong + r"\b", clean) and not named:
        return None
    if _other_signer(name, raw) or _namesake(name, raw) or _too_late(name, title, desc):
        return None
    if not named:
        if not any(_name_spots(n, t) for n in names) or (AUT_LOT.search(t) and not AUT_YES.search(t)):
            return None
        if re.search(AUT_ABOUT + who, t) or (writer and " in memoriam " in t and not re.match(r" (?:livro )?" + who, t)):
            return None
        # Artista que não escreve livros, só referido no fim do título: "assinado pelo autor" é de quem escreveu.
        if not writer and name not in AUT_AUTHORS and not shop and min(x for n in names for x, _ in _name_spots(n, t)) > 40 \
                and not re.search(AUT_WORD + r" (?:\w+ ){0,3}?(?:artista|pintora?|artist)\b", clean):
            return None
        # O artista só ilustrou: "autografado" refere-se em princípio ao autor do texto.
        if not writer and re.search(r"\b(?:ilustra\w*|illustrat\w*|capa|desenhos|gravuras|il) (?:\w+ ){0,3}?(?:de|do|da|por|by|) ?" + who + r"\b", clean) \
                and not re.search(AUT_WORD + r" (?:\w+ ){0,3}?(?:artista|pintora?|artist)\b", clean):
            return None
    # Num cartaz ou reprodução, "assinado" é quase sempre a assinatura impressa.
    if is_print and not is_book and not AUT_HAND.search(clean):
        return None
    if AUT_LOT.search(t):
        return 1, "Lote de vários livros: confirma qual está autografado"
    # Obra gráfica descrita só no texto ("Técnica: Litografia"): não é um livro.
    if not writer and not shop and not is_print and not AUT_STRONG.search(t):
        book, art = AUT_STRONG.search(d), AUT_ART.search(d)
        if art and (not book or art.start() < book.start()) and not re.search(r"\bbook|\bhardcover\b|\bhardback\b", t):
            return None
    detail = next((label for label, rx in AUT_DETAIL if rx.search(clean)), "")
    if shop:
        return 2, "Livraria indica: " + (detail or "autografado")
    if detail:
        return 2, "Vendedor indica: " + detail
    if not any(_name_spots(n, t) for n in names) and writer:
        return None  # o título é de outro livro e só uma frase solta fala do autógrafo
    return 1, "Só o vendedor diz que está autografado"


def aut_quote(title, desc):
    """O que o anúncio diz sobre a assinatura, palavra por palavra (só da descrição)."""
    rx = re.compile(r"autograf|aut[oó]graf|dedicat[oó]ria|assinad|assinatura|rubricad|\bsigned\b|inscribed|firmad", re.I)
    text = " ".join(str(desc).split())
    hits = [m for m in rx.finditer(text) if not re.match(r"assinaturas? de posse", text[m.start():], re.I)]
    if not hits:
        return ""
    best = next((m for m in hits if re.search(r"autor|artista|pintor|poeta|mão|punho|manuscrit|numerad", text[m.start():m.end() + 60], re.I)), hits[0])
    a = text.rfind(" ", 0, max(0, best.start() - 25)) + 1 if best.start() > 25 else 0
    b = best.end() + 65
    b = len(text) if b >= len(text) else text.rfind(" ", 0, b)
    return ("…" if a else "") + text[a:b].strip(" .;,") + ("…" if b < len(text) else "")


def set_aut(it, info, who, desc):
    it["aut"], it["aut_ev"] = info
    quote = aut_quote(it.get("title"), desc)
    if quote:
        it["aut_txt"] = quote
    if who != it.get("artist"):
        it["aut_by"] = who  # livro de um artista seguido, assinado por um escritor


def aut_plan():
    names = list(app.ARTISTS) + WRITERS
    plan = [(a, f"{a} {w}", s) for s, words in AUT_QUERIES.items() for w in words for a in names]
    plan += [(a, f"{a} {w}", s) for s, words in AUT_ARTIST_QUERIES.items() for w in words for a in app.ARTISTS]
    if "eBay" in AREAS["Usados"]:  # os artistas já vêm completos da pesquisa normal do eBay
        plan += [(a, f"{a} signed", "eBay") for a in WRITERS]
    return plan + [(a, a, s) for s in AUT_SHOPS for a in WRITERS]  # os artistas já vêm da pesquisa normal


def aut_area(name, source):
    if name in WRITERS:
        return AUT_AREA
    return "Usados" if source in AREAS["Usados"] else "Livros"


def mark_sections(it, followed):
    """Marca o anúncio para as secções dos Usados: "Banda desenhada" (bd), "Catálogos" (cat)
    e "Autografados" (aut)."""
    if not it.get("aut"):
        info = aut_info(it, followed)
        if info:
            set_aut(it, info, it.get("artist"), it.get("description") or "")
    if it.get("area") == AUT_AREA:
        return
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


# Plataformas grandes: cada uma tem a sua fila e correm ao mesmo tempo. Galerias e livrarias vão todas
# na mesma fila, uma de cada vez: muitas partilham o alojamento e, com pedidos simultâneos, 13 recusaram
# a pesquisa (HTTP 403/429, 30-12-2026).
OWN_LANE = {"OLX": "OLX", "CustoJusto": "CustoJusto", "Vinted": "Vinted", "Wallapop": "Wallapop", "Marktplaats": "Marktplaats",
            "eBay": "eBay", "eBay Livros": "eBay", "IberLibro / AbeBooks": "IberLibro"}
SHOP_PAUSE = 0.3  # segundos entre pedidos às galerias e livrarias
GIVE_UP = 5  # uma fonte que falha as primeiras pesquisas todas não volta a ser incomodada nesta execução


def run_lanes(jobs, deadline, limit):
    """jobs: (texto, fonte, dados). Devolve, pela ordem dos jobs, (texto, fonte, dados, resultados ou None, erro)
    para cada pesquisa que chegou a correr."""
    lanes, done = {}, {}
    for n, (query, source, data) in enumerate(jobs):
        lanes.setdefault(OWN_LANE.get(source, "lojas"), []).append((n, query, source, data))

    def work(lane):
        ok, failed = set(), {}
        for n, query, source, data in lanes[lane]:
            if time.time() > deadline:
                break
            if source not in ok and failed.get(source, 0) >= GIVE_UP:
                done[n] = (query, source, data, None, RuntimeError("fonte sem resposta; pesquisa interrompida"))
                continue
            if lane == "lojas":
                _pause(SHOP_PAUSE)
            try:
                done[n] = (query, source, data, app.search_one(source, query, "Todas", limit, []), None)
                ok.add(source)
            except Exception as exc:  # noqa: BLE001
                done[n] = (query, source, data, None, exc)
                failed[source] = failed.get(source, 0) + 1

    if lanes:
        with ThreadPoolExecutor(len(lanes)) as ex:
            list(ex.map(work, lanes))
    return [done[n] for n in sorted(done)]


@contextmanager
def all_words_match():
    """As palavras da pesquisa podem aparecer por qualquer ordem no anúncio."""
    from scout_engine import adapters as ad
    saved = ad.artist_in, getattr(app, "artist_in", None)
    try:
        ad.artist_in = _all_words_in
        if saved[1] is not None:
            app.artist_in = _all_words_in
        yield
    finally:
        ad.artist_in = saved[0]
        if saved[1] is not None:
            app.artist_in = saved[1]


def run_plan(plan, deadline):
    """Faz as pesquisas (artista, texto, fonte) sem o filtro do nome.
    Devolve (artista, texto, fonte, resultados ou None, erro) para cada uma que chegou a correr."""
    with open_search():
        return [(artist, query, source, rows, exc) for query, source, artist, rows, exc in
                run_lanes([(q, s, a) for a, q, s in plan], deadline, 200)]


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

    deadline = started + args.max_minutos * 60
    jobs = [(artist, source, area) for area, sources in AREAS.items() for source in sources
            for artist in artists if area in ARTIST_AREAS.get(artist, (area,))]
    stats = {(area, source): {"area": area, "source": source, "ok": 0, "failed": 0, "results": 0, "errors": []}
             for area, sources in AREAS.items() for source in sources}
    done = run_lanes(jobs, deadline, 60)
    for artist, source, area, rows, exc in done:
        st = stats[area, source]
        if exc is not None:
            st["failed"] += 1
            if len(st["errors"]) < 3:
                st["errors"].append(f"{artist}: {type(exc).__name__}: {str(exc)[:160]}")
            continue
        st["ok"] += 1
        st["results"] += len(rows)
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
    for (area, source), st in stats.items():
        if st["ok"] + st["failed"] < sum(1 for _, s, a in jobs if (a, s) == (area, source)):
            st["errors"].append("tempo máximo atingido")
        status.append(st)
        print(f"{area:7} {source:40} ok={st['ok']:3} falhas={st['failed']:3} resultados={st['results']}")
    print(f"Pesquisa por artista: {(time.time() - started) / 60:.0f} min", flush=True)

    # Imprensa Nacional-Casa da Moeda: tudo o que seja arte impressa por eles, de qualquer artista.
    if not args.so_extra:
        st = {"area": "Usados", "source": "Imprensa Nacional (pesquisa)", "ok": 0, "failed": 0, "results": 0, "errors": []}
        done = run_lanes([(q, s, None) for q in INCM_QUERIES for s in INCM_SOURCES], deadline, 60)
        with all_words_match():
            done += run_lanes([(q, s, None) for q in INCM_TECH_QUERIES for s in INCM_TECH_SOURCES], deadline, 60)
        for query, source, _, rows, exc in done:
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
        with all_words_match():
            done = run_lanes([(f"{a} {w}", s, a) for a in artists if a in app.ARTISTS for w in REPRO_QUERIES for s in REPRO_SOURCES], deadline, 60)
        for query, source, artist, rows, exc in done:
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
                item.update(key=k, area="Usados", query=query, artist=artist)
                if is_sold_text(item) or not _ad.artist_in(artist, str(item.get("title", "")) + " " + str(item.get("description", ""))):
                    continue
                if k not in found:
                    found[k] = item
                    st["results"] += 1
        status.append(st)
        print(f"Usados  Reproduções (pesquisa)                   ok={st['ok']:3} falhas={st['failed']:3} resultados={st['results']}")

    # Banda desenhada, catálogos e autografados: pesquisas próprias.
    if not args.so_extra:
        followed = set(app.ARTISTS)
        bd_plan = [(a, w if not need else f"{w} {a if need == '*' else need}", s)
                   for a, w, need in BD_WORKS for s in BD_TITLE_SOURCES] + \
                  [(a, f"{a} banda desenhada", s) for a in app.ARTISTS for s in BD_SOURCES] + \
                  [(a, f"{a} {w}", s) for a in app.ARTISTS for w in ("ilustrações", "infantil") for s in ("OLX", "CustoJusto")]
        cat_plan = [(a, f"{a} {w}", s) for a in app.ARTISTS for w in CAT_QUERIES for s in CAT_SOURCES]
        for label, plan, area_of, wanted in (
                ("Banda desenhada (pesquisa)", bd_plan, lambda a, s: "Usados" if s in AREAS["Usados"] else "Livros",
                 lambda it, full: is_bd(it, followed, full)),
                ("Catálogos (pesquisa)", cat_plan, lambda a, s: "Usados",
                 lambda it, full: bool(_artist_spots(it["artist"], it["title"] + " " + full)) and is_catalogo(it, followed)),
                ("Autografados (pesquisa)", aut_plan(), aut_area, lambda it, full: aut_info(it, followed, full))):
            st = {"area": "Usados", "source": label, "ok": 0, "failed": 0, "results": 0, "errors": []}
            t0 = time.time()
            done = run_plan(plan, deadline)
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
                    item.update(key=k, area=area_of(artist, source), query=query, artist=artist)
                    full = r.get("_full") or str(item.get("description") or "")
                    hit = None if is_sold_text(item) else wanted(item, full)
                    if not hit:
                        continue
                    # A descrição guardada é cortada: a decisão fica já tomada.
                    if label.startswith("Autografados"):
                        it = found.setdefault(k, item)
                        if hit[0] > it.get("aut", 0):
                            set_aut(it, hit, artist, full)
                        st["results"] += 1
                    elif label.startswith("Banda"):
                        found.setdefault(k, item)["bd"] = True
                        st["results"] += 1
                    elif k not in found:
                        found[k] = item
                        st["results"] += 1
            status.append(st)
            print(f"Usados  {label:40} ok={st['ok']:3} falhas={st['failed']:3} resultados={st['results']} ({(time.time() - t0) / 60:.0f} min)", flush=True)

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
        if it.get("area") != AUT_AREA and (it.get("incm") or is_incm(it)):
            it["incm"] = True
        if is_repro(it, set(app.ARTISTS)):
            it["repro"] = True
        else:
            it.pop("repro", None)
        mark_sections(it, set(app.ARTISTS))

    items.sort(key=lambda x: (x.get("first_seen", ""), x.get("price") or 0), reverse=True)
    out = {
        "app": "Caça à Arte Scout", "version": app.VERSION, "updated": run_at,
        "duration_s": round(time.time() - started), "artists": app.ARTISTS + extras, "writers": WRITERS,
        "new_count": len(new_items), "removed_unavailable": removed_unavailable, "status": status, "items": items,
    }
    RESULTS.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"\n{len(items)} anúncios ({len(new_items)} novos, {kept} mantidos de fontes que falharam) em {out['duration_s']} s")
    first_run = not old_items
    if not any(it.get("area") == AUT_AREA for it in old_items.values()):
        new_items = [it for it in new_items if it.get("area") != AUT_AREA]  # 1.ª pesquisa dos escritores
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
