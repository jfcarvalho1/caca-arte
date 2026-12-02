import sys
sys.path.insert(0, "scout")
import Caca_Arte_Scout as app
for a in ["Filipe Curado", "Paula Rego", "Cruzeiro Seixas", "Noronha da Costa", "José de Guimarães"]:
    try:
        r = app.DIRECT_ART["Galeria Sete"](a, "Todas", 60)
        print("RES", a, len(r), [(x["title"][:55], x["price"]) for x in r[:4]])
    except Exception as e:
        print("RES", a, "ERRO", str(e)[:200])
