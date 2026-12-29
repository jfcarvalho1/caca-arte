import sys, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent))
import scout_runner as r

F = set(r.app.ARTISTS)


def ad(title, artist, desc="", area="Usados", source="OLX"):
    return {"title": title, "artist": artist, "description": desc, "area": area, "source": source}


def level(*a, **kw):
    info = r.aut_info(ad(*a, **kw), F)
    return info[0] if info else 0


class Aceites(unittest.TestCase):
    def test_com_pormenores(self):
        self.assertEqual(level("Livro José de Guimarães Autografado", "José de Guimarães", "Exemplar com dedicatória manuscrita do artista, José de Guimarães."), 2)
        self.assertEqual(level("Grande Cartaz Litográfico José de Guimarães 1985", "José de Guimarães", "Assinado pela mão do próprio artista."), 2)
        self.assertEqual(level("Livro Cargaleiro – Obra Gravada", "Manuel Cargaleiro", "Exemplar autografado pelo artista, com dedicatória datada de 1997"), 2)
        self.assertEqual(level("Paula Rego limited edition book ed 250-Signed and numbered", "Paula Rego", source="eBay"), 2)

    def test_escritores(self):
        self.assertEqual(level("Levantado do Chão, José Saramago, 1.ª edição", "José Saramago", "Com dedicatória autógrafa do autor."), 2)
        self.assertEqual(level("BICHOS. — TORGA. (Miguel)", "Miguel Torga", "Exemplar com dedicatória do autor.", area="Autografados", source="IberLibro / AbeBooks"), 2)
        self.assertEqual(level("Livro Agustina Bessa Luís A Sibila", "Agustina Bessa-Luís", "Assinado à mão pela autora"), 2)

    def test_so_a_palavra_fica_a_parte(self):
        self.assertEqual(level("José Saramago Ensaio sobre a Cegueira autografado", "José Saramago", source="Vinted"), 1)
        self.assertEqual(level("Paula Rego - Jane Eyre Enitharmon Editions Signed HB Book", "Paula Rego", source="eBay"), 1)


class Recusados(unittest.TestCase):
    def test_nao_e_autografo(self):
        for t, a, d in [
            ("Livro Nome de Guerra Almada Negreiros", "Almada Negreiros", "Assinatura de posse, miolo limpo"),
            ("Verso de Autografia - Mário Cesariny", "Mário Cesariny", "Livro"),
            ("Autografia e Outros Poemas, Mário Cesariny", "Mário Cesariny", "Livro"),
            ("Livro Lisboa 1898 José-Augusto França", "José-Augusto França", "Com dedicatória particular."),
            ("Livro José Saramago", "José Saramago", "Exemplar sem assinaturas"),
            ("Livro José Saramago", "José Saramago", "Tem uma dedicatória."),
            ("Cartaz 25 de Abril, Vieira da Silva", "Vieira da Silva", "assinado por Vieira da Silva"),
            ("Poster Cargaleiro", "Manuel Cargaleiro", "assinado por impressão"),
        ]:
            self.assertEqual(level(t, a, d), 0, t)

    def test_assinado_por_outra_pessoa(self):
        for t, a, d in [
            ("Livro Dedicácias Jorge de Sena", "Jorge de Sena", "tiragem numerada e assinada por Mécia de Sena"),
            ("SILVA (CELINA) – ALMADA NEGREIROS: A BUSCA", "Almada Negreiros", "valorizado com dedicatória da autora."),
            ("As cartas jogadas. Romance. — GUIMARÃES, Jorge", "Manuel Cargaleiro", "Bom exemplar. Dedicatória autógrafa. Capa de Manuel Cargaleiro."),
            ("Livro Quadrante Solar Armindo Rodrigues Autografado", "José-Augusto França", "dedicatória autógrafa dirigida a José-Augusto França."),
            ("Livro sobre José Saramago", "José Saramago", "autografado por José Sobral"),
            ("Livro A Política Externa Marcus de Noronha da Costa Autografado", "Noronha da Costa", "dedicatória assinada pelo autor"),
            ("Livro autografado de Augusto Vieira da Silva", "Vieira da Silva", "dedicatória do autor"),
        ]:
            self.assertEqual(level(t, a, d), 0, t)

    def test_editado_depois_da_morte(self):
        d = "Com dedicatória autógrafa do autor."
        self.assertEqual(level("Livro Caim, José Saramago, 2009", "José Saramago", d), 2)
        self.assertEqual(level("Livro Caim, José Saramago, 2015", "José Saramago", d), 0)
        self.assertEqual(level("Livro Bichos, Miguel Torga (1907-1995)", "Miguel Torga", d + " Edição de 1970"), 2)

    def test_obras_e_objectos(self):
        self.assertEqual(level("Serigrafia Júlio Resende assinada à mão", "Júlio Resende", "Vem no livro da obra"), 0)
        self.assertEqual(level("Balón de fútbol firmado por Marta Vieira da Silva", "Vieira da Silva", source="eBay"), 0)
        self.assertEqual(level("Paula Rego livro assinado à mão pela artista", "Paula Rego", area="Arte"), 0)


class Marcas(unittest.TestCase):
    def test_marca_e_area(self):
        it = ad("Livro José Saramago", "José Saramago", "Dedicatória autógrafa do autor", area=r.AUT_AREA)
        r.mark_sections(it, F)
        self.assertEqual((it["aut"], it["aut_ev"]), (2, "Vendedor indica: dedicatória manuscrita"))
        self.assertNotIn("cat", it)
        self.assertEqual(r.aut_area("José Saramago", "OLX"), "Autografados")
        self.assertEqual(r.aut_area("Paula Rego", "In-Libris"), "Livros")

    def test_fontes_do_plano_existem(self):
        known = {s for v in r.AREAS.values() for s in v} | {"eBay"}
        self.assertTrue({s for _, _, s in r.aut_plan()} <= known)


if __name__ == "__main__":
    unittest.main()
