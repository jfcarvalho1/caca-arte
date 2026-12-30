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

    def test_aceites_reais_de_30_12(self):
        for t, a, d in [
            ("Unicórnio/Bicórnio/Tricórnio", "José-Augusto França", "Livro nº 7 de 30, da tiragem especial, assinado pelo organizador José Augusto França."),
            ("Primeira edição-Sophia de Mello Breyner – assinada pela autora", "Sophia de Mello Breyner", "tiragem especial assinada pela autora Navegações. Primeira edição."),
            ("As portas que Abril Abriu, Ary dos Santos", "Ary dos Santos", "Poema de José Carlos Ary dos Santos. Com dedicatória do autor."),
            ("Livro Obra Poética Manuel da Fonseca Autografado", "Manuel da Fonseca", "dedicatória manuscrita, assinada pelo autor. Autografado. Prefácio de Mário Dionísio."),
            ("Urbano Tavares Rodrigues-As Aves da Madrugada (1971) Assinado", "Urbano Tavares Rodrigues", "Com Assinatura e Dedicatória do Autor Em Bom Estado Geral Descrição Física"),
            ("Livro Antologia Poética Federico García Lorca", "Eugénio de Andrade", "Edição numerada e rubricada pelo tradutor Eugénio de Andrade."),
        ]:
            self.assertEqual(level(t, a, d), 2, t)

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

    def test_casos_reais_de_30_12(self):
        for t, a, d in [
            ("RIBEIRO. (Aquilino) — O HOMEM DA NAVE. [COM DEDICATÓRIA DO FILHO DO AUTOR]", "Aquilino Ribeiro", ""),
            ("Livro Da Prata ao Ouro Mário Coelho Autografado", "Agustina Bessa-Luís", "dedicatória manuscrita assinada pelo autor . Autografado . Texto introdutório de Agustina Bessa-Luís"),
            ("Jose Saramago- Signed Photograph (Nobel Prize 1998)", "José Saramago", ""),
            ("Livro Contos da Montanha Miguel Torga", "Miguel Torga", "exemplares numerados e com uma assinatura (carimbo) de Miguel Torga."),
            ("Pedras lavradas, contos 1951 de Miguel Torga", "Miguel Torga", "Apresenta pequena marca de posse autografada."),
            ("OS DEZASSETE BRASÕES de Agustina Bessa-Luís", "Agustina Bessa-Luís", "Autografado pelo Governador Civil do Porto"),
            ("Morfogenia Mario Dias Ramos assinada pelo autor", "Herberto Helder", "datado e assinado pelo autor na dedicatoria Biografia em palavars de Herberto Helder"),
            ("COMPANHEIRA DOS HOMENS de Sidónio Muralha - Capa de Júlio Pomar", "Júlio Pomar", "belíssima capa assinada por Júlio Pomar."),
            ("Isabel Ary dos Santos Jardim - Poemas no Tempo - Autografado", "Ary dos Santos", "com dedicatória"),
            ("O Cavaleiro de Oliveira, O Sr. Aquilino Ribeiro e Eu de A. Gonçalves", "Aquilino Ribeiro", "valorizado com uma dedicatória do autor."),
            ("Adelino Vieira Neves-Ferreira de Castro-In Memoriam", "Ferreira de Castro", "250 Exemplares numerada e Assinada pelo autor"),
            ("À LUZ DA KABBALAH de José Cunha Rodrigues - AUTOGRAFADO", "Valter Hugo Mãe", "Com dedicatória e Autógrafo do Autor Prefácio de Valter Hugo Mãe"),
            ("Júlio Pomar. 104 da edição de 150, numerada e assinada pelo autor", "Júlio Pomar", "Técnica: Litografia"),
            ("Livro Revista Egoísta Edição 50ª", "Agustina Bessa-Luís", "um excerto de um ensaio assinado por Agustina Bessa-Luís"),
            ("O Cão de Sócrates - António Ribeiro", "Manuel Alegre", "um livro de poemas autografado pelo Manuel Alegre (ainda por abrir!)"),
            ("A Graça do Evaristo C/Saramago dedicatória de Evaristo", "José Saramago", "Inclui dedicatória manuscrita e assinatura original do autor"),
            ("Livro Camões dirige-se aos seus contemporâneos, Jorge de Sena", "Jorge de Sena", "desenhos de José Rodrigues assinados à mão"),
            ("Livros de Mário de Carvalho, Lídia Jorge e outros", "Lídia Jorge", "Está autografado Autor: Helena Malheiro"),
        ]:
            self.assertEqual(level(t, a, d), 0, t)
        self.assertEqual(r.aut_info(ad("Escultura de José Saramago", "José Saramago", "numerada e assinada pelo autor", r.AUT_AREA, "In-Libris"), F), None)

    def test_lote_fica_a_parte(self):
        self.assertEqual(level("Saldos livros Saramago e outros desde 2E", "José Saramago", "Todos os nomes, assinado por Saramago com dedicatória"), 1)

    def test_editado_depois_da_morte(self):
        d = "Com dedicatória autógrafa do autor."
        self.assertEqual(level("Livro Caim, José Saramago, 2009", "José Saramago", d), 2)
        self.assertEqual(level("Livro Caim, José Saramago, 2015", "José Saramago", d), 0)
        self.assertEqual(level("Livro Bichos, Miguel Torga (1907-1995)", "Miguel Torga", d + " Edição de 1970"), 2)

    def test_obras_e_objectos(self):
        self.assertEqual(level("Serigrafia Júlio Resende assinada à mão", "Júlio Resende", "Vem no livro da obra"), 0)
        self.assertEqual(level("Balón de fútbol firmado por Marta Vieira da Silva", "Vieira da Silva", source="eBay"), 0)
        self.assertEqual(level("Paula Rego livro assinado à mão pela artista", "Paula Rego", area="Arte"), 0)


class Filas(unittest.TestCase):
    def test_lojas_uma_de_cada_vez_e_desistir(self):
        import threading
        lock, busy, calls, clash = threading.Lock(), set(), [], []

        def fake(source, query, *a):
            lane = r.OWN_LANE.get(source, "lojas")
            with lock:
                if lane in busy:
                    clash.append(source)
                busy.add(lane)
                calls.append(source)
            r._pause(0.001)
            with lock:
                busy.discard(lane)
            if source == "Mbooks":
                raise RuntimeError("HTTP 403")
            return [query]

        jobs = [(str(n), s, None) for s in ("Mbooks", "In-Libris", "OLX") for n in range(8)]
        with mock.patch.object(r.app, "search_one", fake), mock.patch.object(r, "SHOP_PAUSE", 0):
            out = r.run_lanes(jobs, r.time.time() + 60, 60)
        self.assertEqual(clash, [])
        self.assertEqual(calls.count("Mbooks"), r.GIVE_UP)
        self.assertEqual([(q, s) for q, s, *_ in out], [(q, s) for q, s, _ in jobs])
        self.assertEqual(sum(1 for x in out if x[4] is None), 16)


class Marcas(unittest.TestCase):
    def test_quem_assinou_e_excerto(self):
        it = ad("Livro Aquela Nuvem e Outras Eugénio de Andrade", "Júlio Resende")
        d = "Peso: 300 g. Exemplar valorizado por dedicatória autógrafa de Eugénio de Andrade, dirigida a um poeta."
        r.set_aut(it, r.aut_info(dict(it, artist="Eugénio de Andrade"), F, d), "Eugénio de Andrade", d)
        self.assertEqual((it["aut"], it["aut_by"]), (2, "Eugénio de Andrade"))
        self.assertIn("dedicatória autógrafa de Eugénio", it["aut_txt"])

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
