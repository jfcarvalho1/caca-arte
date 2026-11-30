import urllib.request, urllib.parse, json, http.cookiejar, os, gzip, ssl, certifi
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
ctx=ssl.create_default_context(cafile=certifi.where())
q="julio pomar"; qq=urllib.parse.quote(q); qp=urllib.parse.quote_plus(q)
T={
 "vinted_home":"https://www.vinted.pt/",
 "vinted_api":f"https://www.vinted.pt/api/v2/catalog/items?search_text={qq}&per_page=20",
 "wallapop":f"https://api.wallapop.com/api/v3/search?keywords={qq}&source=search_box",
 "wallapop2":f"https://api.wallapop.com/api/v3/general/search?keywords={qq}&filters_source=search_box",
 "todocoleccion":f"https://www.todocoleccion.net/buscador?bu={qp}",
 "ebay_es":f"https://www.ebay.es/sch/i.html?_nkw={qp}",
 "ebay_com":f"https://www.ebay.com/sch/i.html?_nkw={qp}",
 "kleinanzeigen":"https://www.kleinanzeigen.de/s-julio-pomar/k0",
 "catawiki":f"https://www.catawiki.com/buyer/api/v1/search?q={qq}",
 "milanuncios":f"https://www.milanuncios.com/anuncios/?s={qp}",
 "leboncoin":f"https://www.leboncoin.fr/recherche?text={qp}",
 "subito":f"https://www.subito.it/annunci-italia/vendita/usato/?q={qp}",
 "marktplaats":f"https://www.marktplaats.nl/lrp/api/search?query={qq}&limit=10",
}
cj=http.cookiejar.CookieJar()
op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj),urllib.request.HTTPSHandler(context=ctx))
os.makedirs("probe/out",exist_ok=True); summ={}
for k,u in T.items():
    h={"User-Agent":UA,"Accept-Language":"pt-PT,pt;q=0.9,en;q=0.8","Accept":"text/html,application/json,*/*","Accept-Encoding":"gzip"}
    if k.startswith("wallapop"): h.update({"X-DeviceOS":"0","Origin":"https://es.wallapop.com","Referer":"https://es.wallapop.com/"})
    try:
        r=op.open(urllib.request.Request(u,headers=h),timeout=25); b=r.read()
        if r.headers.get("Content-Encoding")=="gzip": b=gzip.decompress(b)
        st=r.status
    except urllib.error.HTTPError as e:
        b=e.read() or b""; st=e.code
        try: b=gzip.decompress(b)
        except Exception: pass
    except Exception as e:
        b=str(e).encode(); st="ERR"
    open(f"probe/out/{k}.txt","wb").write(b[:400000])
    summ[k]=[st,len(b)]
json.dump(summ,open("probe/out/_summary.json","w"),indent=1)
