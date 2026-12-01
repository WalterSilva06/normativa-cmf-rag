from normativa_cmf.busqueda import fusionar_rrf


def test_rrf_suma_los_rangos_de_ambas_listas():
    # 1: 1/61 + 1/62; 3: 1/63 + 1/61; 2: 1/62
    assert fusionar_rrf([[1, 2, 3], [3, 1]]) == [1, 3, 2]


def test_rrf_empate_conserva_el_orden_de_aparicion():
    assert fusionar_rrf([[1, 2], [2, 1]]) == [1, 2]
    assert fusionar_rrf([[2, 1], [1, 2]]) == [2, 1]


def test_rrf_id_en_una_sola_lista():
    # 1 y 3 empatan con 1/61 cada uno; 2 queda con 1/62
    assert fusionar_rrf([[1, 2], [3]]) == [1, 3, 2]


def test_rrf_listas_vacias():
    assert fusionar_rrf([[], []]) == []
    assert fusionar_rrf([]) == []


def test_rrf_corta_en_el_limite():
    assert fusionar_rrf([list(range(20))]) == list(range(8))
    assert fusionar_rrf([list(range(20))], limite=3) == [0, 1, 2]
