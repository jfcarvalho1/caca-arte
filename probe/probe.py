import sys, time
sys.path.insert(0, "scout")
import Caca_Arte_Scout as app
for src in ["Wallapop", "Vinted", "Kleinanzeigen", "Marktplaats", "2dehands"]:
    for art in ["Cruzeiro Seixas", "Júlio Pomar", "Paula Rego", "Almada Negreiros"]:
        t = time.time()
        try:
            r = app.DIRECT_USED[src](art, "Todas", 60)
            print("RES", src, art, len(r), round(time.time()-t, 1), [(x["title"][:40], x["price"]) for x in r[:2]])
        except Exception as e:
            print("RES", src, art, "ERRO", type(e).__name__, str(e)[:150])
