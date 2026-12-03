"""As rotas que sobraram fora das comparações, e o que só o motor carrega."""
import pytest
from fastapi.testclient import TestClient

from leilao.api.main import app
from leilao.api.schemas import CompareRequest
from leilao.api.service import build_config
from leilao.comparison import ARMS, run_comparison


@pytest.fixture(autouse=True)
def results_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("LEILAO_RESULTS_DIR", str(tmp_path / "resultados"))
    return tmp_path / "resultados"


@pytest.fixture
def client():
    return TestClient(app)


def test_health(client):
    """Vivo, e o teto de workers da máquina: é dele que o formulário tira o
    máximo do campo, porque o front não sabe quantos núcleos o servidor tem."""
    from leilao.config import DEFAULT_WORKERS, MAX_WORKERS

    assert client.get("/health").json() == {
        "status": "ok",
        "workers_max": MAX_WORKERS,
        "workers_padrao": DEFAULT_WORKERS,
    }
    assert MAX_WORKERS >= 1


COMPARE_SCENARIO = {
    "disciplines": [
        {"name": "Cálculo I", "classes": 6, "hours": 60, "unlocks": ["Física I"], "entry": True},
        {"name": "Programação", "classes": 6, "hours": 60, "unlocks": [], "entry": True},
        {"name": "Física I", "classes": 6, "hours": 60, "unlocks": [], "entry": False},
    ],
    "class_size": 2,
    "performance": {"mode_grade": 8.0, "zero_rate": 0.005, "max_rate": 0.008},
    "max_hours": 360,
    "availability": {"hours_sd": 17.5, "full_load_rate": 0.9},
    "selectivity_mean": -50.0,
    "periods": 3,
    "students_per_entry_class": 1,
    "rounds": 2,
    "seed": 5,
}


def test_a_scenario_saved_with_band_cuts_still_builds():
    """Bancos antigos guardam o cenário com `grade_cuts` e `demand_cuts`, que
    eram da simulação e hoje são só da tela de resultados. O cenário antigo
    tem de continuar abrindo, e dar a mesma configuração sem eles.
    """
    antigo = {
        **COMPARE_SCENARIO,
        "runs": 2,
        "grade_cuts": [5.0, 6.0, 7.0, 8.0],
        "demand_cuts": [0.25, 0.5, 0.75],
    }
    config = build_config(CompareRequest(**antigo))
    assert config == build_config(CompareRequest(**{**COMPARE_SCENARIO, "runs": 2}))
    assert not hasattr(config, "grade_cuts")
    assert not hasattr(config, "demand_cuts")


def _engine_comparison(runs: int = 2):
    """A comparação pelo motor, para o que a resposta da API já não carrega."""
    request = CompareRequest(**{**COMPARE_SCENARIO, "runs": runs})
    return run_comparison(
        build_config(request), runs=runs, arms=ARMS, workers=1
    )


def test_a_comparison_name_cannot_escape_the_results_folder(client):
    """O nome vem da URL, e é só o que a pasta de resultados contém."""
    for nome in ("..", ".oculto", "sub%2Fdir"):
        assert client.get(f"/experimentos/{nome}").status_code in (400, 404)
        assert client.delete(f"/experimentos/{nome}").status_code in (400, 404)


def test_creating_rejects_an_invalid_run_count(client):
    assert client.post("/experimentos", json={**COMPARE_SCENARIO, "runs": 0}).status_code == 422
    assert client.post("/experimentos", json={**COMPARE_SCENARIO, "runs": 500}).status_code == 422


def test_creating_rejects_an_invalid_scenario(client):
    response = client.post(
        "/experimentos",
        json={**COMPARE_SCENARIO, "students_per_entry_class": 7, "runs": 2},
    )

    assert response.status_code == 400
    assert "vaga garantida" in response.json()["detail"]


def test_the_price_cuts_split_the_offer_and_only_exist_in_the_auction():
    """O preço recorta **turmas**, não alunos — a única família assim.

    Fica no motor e não na resposta: a interface não desenha preço.
    """
    result = _engine_comparison()

    for arm in result.arms:
        cortes = arm.class_prices
        if arm.mechanism != "credits":
            assert cortes == [], f"{arm.key} tem preço sem ter moeda"
            continue
        assert {cut.axis for cut in cortes} == {
            "classes",
            "hours",
            "curriculum_period",
        }
        for cut in cortes:
            assert cut.groups, f"recorte {cut.axis} sem grupo"
            for group in cut.groups:
                faixas = group.values["mean_price"]
                assert len(faixas) == len(group.x) == len(group.n)
                assert any(f is not None for f in faixas)
                assert all(f is None or f[0] >= 1 for f in faixas)


def test_compare_reports_the_allocation_time_of_every_round():
    """O custo de rodar o mecanismo sai por braço, um ponto por (período, rodada).

    Fica no motor e não na resposta, pelo mesmo motivo do preço.
    """
    result = _engine_comparison()

    for arm in result.arms:
        series = arm.allocation_seconds
        assert series, f"braço {arm.key} saiu sem tempo de alocação"
        for period in series:
            assert 1 <= len(period) <= COMPARE_SCENARIO["rounds"]
            assert all(value >= 0 for value in period)
