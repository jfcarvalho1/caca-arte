import urllib.request, urllib.parse, json, http.cookiejar, os, gzip, ssl, certifi
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
ctx=ssl.create_default_context(cafile=certifi.where())
qq=urllib.parse.quote("cruzeiro seixas")
T=[
 #("wall_lis",f"https://api.wallapop.com/api/v3/search?keywords={qq}&source=search_box&latitude=38.7223&longitude=-9.1393&order_by=newest"),
 #("wall_mad",f"https://api.wallapop.com/api/v3/search?keywords={qq}&source=search_box&latitude=40.4168&longitude=-3.7038"),
 ("vint_home","https://www.vinted.pt/"),
 ("vint_html",f"https://www.vinted.pt/catalog?search_text={qq}"),
 ("vint_api",f"https://www.vinted.pt/api/v2/catalog/items?page=1&per_page=24&search_text={qq}&order=newest_first"),
 #("klein","https://www.kleinanzeigen.de/s-cruzeiro-seixas/k0"),
 #("subito",f"https://www.subito.it/annunci-italia/vendita/usato/?q={qq}"),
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
    t=b.decode("utf-8","replace")
    if k.startswith("vint"):
        import re
        ids=re.findall(r'/items/(\d+)-([a-z0-9-]+)',t)
        print(k,st,len(t),"items:",len(set(ids)),list(dict.fromkeys(ids))[:5])
        for mk in ['"catalogItems"','"items":[','"price":{"amount"','"title":"']:
            i=t.find(mk); print("  ",mk,i, re.sub(r'[A-Za-z0-9_-]{60,}','X',t[i:i+400]) if i>=0 else "")
        if k=="vint_html" and ids:
            sl=[x for x in ids if "cruzeiro" in x[1]][0]
            for j,mm in enumerate(re.finditer(re.escape(sl[0]),t)):
                if j>5: break
                a=mm.start(); print("CTX",j,re.sub(r'[A-Za-z0-9_-]{70,}','X',t[a-700:a+900]).replace("\n"," "))
        if k=="vint_api": print(re.sub(r'[A-Za-z0-9_.-]{60,}','X',t[:600]))
    else:
        open(f"probe/out/{k}.txt","wb").write(b)
    summ[k]=[st,len(b),[c.name for c in cj if "vinted" in c.domain]]
json.dump(summ,open("probe/out/_summary.json","w"),indent=1)
print(summ)
