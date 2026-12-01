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
             "Art4All", "Culturas Galeria", "TWOART Gallery", "Clube Rastro", "Galeria Nicolau Nasoni"],
    # In7Artes retirada (01-12-2026): páginas de obras sem venda online nem
    # indicação de disponibilidade.
    # P55.art: a Cloudflare recusa servidores na nuvem (HTTP 403); a app lê a P55
    # directamente no iPhone/iPad. Galeria 111: sem loja e recusa o servidor.
    "Livros": ["Alfarrabista Manuel Ferreira", "Livraria Alfarrabista Liliana Queiroz", "Livraria Sá da Costa",
               "Esconderijo dos Livros", "Alfarrabista Caldeira", "Alfarrabista Terra Média", "Livraria Ler com Gosto",
               "Livraria Castro e Silva", "Livraria do Bairro", "Livraria Ultramarina", "Manuseado",
               "Livraria Candelabro", "Doutro Tempo", "Livraria Olisipo", "Khronos Bazaar",
               "In-Libris", "IberLibro / AbeBooks"],
    "Usados": ["OLX", "CustoJusto", "Wallapop", "Vinted", "Marktplaats"],
}
# eBay só entra quando as chaves da API oficial estão configuradas (GitHub Secrets).
if os.environ.get("EBAY_APP_ID") and os.environ.get("EBAY_CERT_ID"):
    AREAS["Usados"].append("eBay")
KEEP_FIELDS = ("artist", "title", "price", "price_text", "currency", "url", "image", "description",
               "source", "availability", "shipping", "listing_id", "published", "location")


import re  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402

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
        if (prev.get("source"), str(prev.get("artist", "")).casefold()) not in ok_pairs:
            try:
                age = (datetime.fromisoformat(run_at) - datetime.fromisoformat(prev.get("last_seen", run_at))).days
            except ValueError:
                age = 0
            if age <= KEEP_FAILED_DAYS and not is_sold_text(prev):
                items.append(prev)
                kept += 1

    items, removed_unavailable = verify_items(items, old_items, run_at)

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
