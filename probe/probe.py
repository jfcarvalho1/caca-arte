import urllib.request, urllib.parse, json, http.cookiejar, os, gzip, ssl, certifi
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
ctx=ssl.create_default_context(cafile=certifi.where())
qq=urllib.parse.quote("cruzeiro seixas")
T=[
 ("wall_lis",f"https://api.wallapop.com/api/v3/search?keywords={qq}&source=search_box&latitude=38.7223&longitude=-9.1393&order_by=newest"),
 ("wall_mad",f"https://api.wallapop.com/api/v3/search?keywords={qq}&source=search_box&latitude=40.4168&longitude=-3.7038"),
 ("vint_home","https://www.vinted.pt/"),
 ("vint_html",f"https://www.vinted.pt/catalog?search_text={qq}"),
 ("vint_api",f"https://www.vinted.pt/api/v2/catalog/items?page=1&per_page=24&search_text={qq}&order=newest_first"),
 ("klein","https://www.kleinanzeigen.de/s-cruzeiro-seixas/k0"),
 ("subito",f"https://www.subito.it/annunci-italia/vendita/usato/?q={qq}"),
]
cj=http.cookiejar.CookieJar()
op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj),urllib.request.HTTPSHandler(context=ctx))
os.makedirs("probe/out",exist_ok=True); summ={}
for k,u in T:
    h={"User-Agent":UA,"Accept-Language":"pt-PT,pt;q=0.9,en;q=0.8","Accept":"text/html,application/json,*/*","Accept-Encoding":"gzip"}
    if k.startswith("wall"): h.update({"X-DeviceOS":"0","Origin":"https://es.wallapop.com","Referer":"https://es.wallapop.com/"})
    if k=="vint_api": h.update({"Accept":"application/json","Referer":"https://www.vinted.pt/catalog"})
    try:
        r=op.open(urllib.request.Request(u,headers=h),timeout=25); b=r.read()
        if r.headers.get("Content-Encoding")=="gzip": b=gzip.decompress(b)
        st=r.status
    except urllib.error.HTTPError as e:
        b=e.read(); st=e.code
        if e.headers.get("Content-Encoding")=="gzip":
            try: b=gzip.decompress(b)
            except Exception: pass
    except Exception as e:
        b=repr(e).encode(); st=-1
    open(f"probe/out/{k}.txt","wb").write(b); summ[k]=[st,len(b),[c.name for c in cj if "vinted" in c.domain]]
json.dump(summ,open("probe/out/_summary.json","w"),indent=1)
print(summ)
