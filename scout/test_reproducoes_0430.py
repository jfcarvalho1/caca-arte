import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import scout_runner as r

F = {"Amadeo de Souza-Cardoso", "Júlio Resende", "Almada Negreiros"}


class Repro(unittest.TestCase):
    def t(self, title, artist="Amadeo de Souza-Cardoso", area="Usados", tipo=""):
        return r.is_repro({"title": title, "artist": artist, "area": area, "tipo": tipo}, F)

    def test_sim(self):
        self.assertTrue(self.t("Pasta Centenário Amadeo de Souza-Cardoso 1987 Gulbenkian"))
        self.assertFalse(self.t("Amadeo de Souza-Cardoso catálogo centenário"))
        self.assertTrue(self.t("Júlio Resende Variações Camonianas 12 serigrafias", "Júlio Resende"))
        self.assertTrue(self.t("Almada Negreiros 26 desenhos edição", "Almada Negreiros"))
        self.assertTrue(self.t("Amadeo portfólio estampas"))
        self.assertFalse(self.t("Vieira da Silva litografia numerada e assinada", "Vieira da Silva"))
        self.assertFalse(self.t("Amadeo quadro", tipo="Reprodução ou cartaz"))

    def test_incm(self):
        self.assertTrue(r.is_repro({"title": "Pasta 10 serigrafias Imprensa Nacional", "artist": "Vários / outros", "incm": True}, F))
        self.assertFalse(r.is_repro({"title": "Problemas Económicos de Moçambique (1956)", "artist": "Vários / outros", "incm": True}, F))
        self.assertFalse(r.is_repro({"title": "A Arte de Furtar", "artist": "Vários / outros", "incm": True}, F))
        self.assertTrue(self.t("Cesariny edição especial acompanhada de serigrafia assinada"))

    def test_estampas(self):
        self.assertTrue(self.t("Estampa Amadeo de Souza-Cardoso"))
        self.assertTrue(r.is_repro({"title": "Estampas Imprensa Nacional", "artist": "Vários / outros", "incm": True}, F))

    def test_nao(self):
        self.assertFalse(self.t("Amadeo de Souza-Cardoso óleo sobre tela"))
        self.assertFalse(self.t("Pasta reproduções", artist="Vários / outros"))
        self.assertFalse(self.t("Pasta Gulbenkian", artist="Artista Desconhecido"))


if __name__ == "__main__":
    unittest.main()
