"""Os schemas da API: o que entra e o que sai de cada rota."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..comparison import ARMS, MAX_RUNS
from ..config import (
    AvailabilityShape,
    DEFAULT_WORKERS,
    MAX_CUTS,
    MAX_WORKERS,
    Mechanism,
    default_warmup,
    horizon_for_window,
)


class DisciplineIn(BaseModel):
    name: str
    classes: int = Field(
        ge=0,
        description="turmas ofertadas, cada uma com `ScenarioIn.class_size` vagas",
    )
    hours: int = Field(gt=0, description="w_x — carga horária")
    unlocks: list[str] = Field(
        default_factory=list,
        description="sucessores — disciplinas que esta desbloqueia. Vazio = terminal.",
    )
    entry: bool = Field(
        default=False,
        description="matrícula garantida de quem ingressa; não pode ter pré-requisito",
    )
    fluctuation: float | None = Field(
        default=None,
        ge=0,
        description=(
            "flutuação própria do gosto por esta disciplina; nula cai na do "
            "cenário. Declarar por disciplina sincroniza a persistência entre "
            "concorrentes, que é o que trava a fila"
        ),
    )
    elective: bool = Field(
        default=False,
        description=(
            "optativa: sem pré-requisito, não é pré-requisito de ninguém, e fica fora "
            "da matrícula garantida. Concluir exige somar `elective_hours` entre as "
            "optativas aprovadas, e não aprovar em cada uma."
        ),
    )


class AvailabilityIn(BaseModel):
    """A distribuição de disponibilidade da população — **uma só**."""

    model_config = ConfigDict(from_attributes=True)

    hours_sd: float = Field(
        default=1.2,
        gt=0,
        description="desvio padrão das horas disponíveis; a média sai dele e da chance",
    )
    full_load_rate: float = Field(
        default=0.10,
        gt=0,
        lt=1,
        description="P(W^[pos] >= W_a) — a chance de o aluno alcançar a carga máxima",
    )

    def to_shape(self) -> AvailabilityShape:
        return AvailabilityShape(
            hours_sd=self.hours_sd, full_load_rate=self.full_load_rate
        )


class ScenarioIn(BaseModel):

    disciplines: list[DisciplineIn] = Field(default_factory=list)
    class_size: int = Field(
        default=25, gt=0, description="alunos por turma — q_x = classes × este"
    )
    approval_rate: float = Field(
        default=0.7,
        gt=0,
        lt=1,
        description=(
            "P_apr — a probabilidade de a nota alcançar n_apr. Parâmetro global: "
            "não há heterogeneidade de desempenho, e o quantil da nota é sorteado "
            "de novo a cada tentativa"
        ),
    )
    grade_sd: float = Field(
        default=2.0,
        gt=0,
        description="σ — o desvio padrão das notas; a média sai dele e de P_apr",
    )
    repetition_gain: float = Field(
        default=1.0,
        ge=0,
        description=(
            "ω — o ganho por repetição: quanto de experiência cada recursada "
            "acrescenta. Em 0 repetir não ajuda; em 1 cada tentativa soma uma "
            "unidade ao denominador do expoente"
        ),
    )
    schedule_mean: float = Field(
        default=0.0,
        allow_inf_nan=False,
        description=(
            "μ do logaritmo do interesse por horário. Não mexe em alocação "
            "nenhuma: o fator de horário é h tomado sobre o melhor horário do "
            "aluno, e a razão cancela e^μ. Existe para a prévia da curva"
        ),
    )
    schedule_sigma: float = Field(
        default=0.6,
        ge=0,
        description=(
            "σ do interesse por horário, a segunda metade do produto que forma o "
            "interesse por turma. Em 0 todas as turmas de uma disciplina valem "
            "igual"
        ),
    )
    schedule_fluctuation: float = Field(
        default=0.25,
        ge=0,
        description="desvio do abalo do quantil do interesse por horário",
    )
    first_seed: int = Field(
        default=1,
        ge=0,
        description=(
            "a seed da primeira simulação do experimento; as seguintes contam de "
            "1 em 1 a partir dela"
        ),
    )
    availability: AvailabilityIn = Field(
        default_factory=AvailabilityIn,
        description=(
            "distribuição de disponibilidade: governa a log-normal das horas "
            "que o aluno tem para o período, sorteada a cada período"
        ),
    )
    availability_fluctuation: float = Field(
        default=0.5,
        ge=0,
        description="desvio do abalo do quantil da disponibilidade",
    )
    selectivity_mean: float = Field(
        default=0.7,
        allow_inf_nan=False,
        description=(
            "μ do logaritmo da seletividade, na **escala do interesse**: "
            "quanto vale, para o aluno, não estudar. A reserva dele é "
            "`S / (S + ΣI)` sobre o interesse das elegíveis"
        ),
    )
    selectivity_sigma: float = Field(
        default=0.6, gt=0, description="σ do logaritmo da seletividade"
    )
    selectivity_fluctuation: float = Field(
        default=0.0,
        ge=0,
        description="desvio do abalo do quantil da seletividade",
    )
    grade_cuts: list[float] = Field(
        default=[5.0, 6.0, 7.0],
        max_length=MAX_CUTS,
        description="pontos de corte do recorte por CR, em [0, 10]",
    )
    demand_cuts: list[float] = Field(
        default=[0.25, 0.5, 0.75],
        max_length=MAX_CUTS,
        description="pontos de corte do recorte por intensidade de demanda, em [0, 1)",
    )
    students_per_entry_class: int = Field(
        default=10,
        ge=1,
        description=(
            "quantos ingressantes entram em cada turma de disciplina de "
            "entrada, no máximo `class_size`. A coorte é isto vezes as turmas "
            "de uma disciplina de entrada, e em regime a população é a coorte "
            "vezes o prazo de jubilamento"
        ),
    )
    slots: int = Field(
        default=11,
        ge=1,
        le=48,
        description=(
            "quantos horários existem. Cada horário é um grupo de exclusão "
            "mútua entre turmas, e as turmas da grade são repartidas entre eles "
            "circularmente. O piso é o maior número de turmas de uma disciplina"
        ),
    )
    interest_fluctuation: float = Field(
        default=0.25,
        ge=0,
        description=(
            "desvio do abalo do quantil do interesse por disciplina. Em 0 a "
            "âncora do aluno vale em todo período; grande o bastante, a posição "
            "dele recomeça. A reflexão preserva a marginal declarada em "
            "qualquer valor"
        ),
    )
    interest_mean: float = Field(
        default=1.0,
        allow_inf_nan=False,
        description=(
            "μ — média do logaritmo da log-normal de onde sai o interesse por "
            "disciplina. Não mexe na utilidade, que normaliza a linha, mas "
            "escala ΣI e com ela a utilidade de reserva: em escala, ele e a "
            "mediana da seletividade se calibram juntos"
        ),
    )
    interest_sigma: float = Field(
        default=1.0,
        gt=0,
        description=(
            "σ — desvio do logaritmo da log-normal de onde sai o interesse por "
            "disciplina — o sorteio que, normalizado sobre a grade e visto pelo "
            "histórico, vira a utilidade. Controla o quanto o aluno diferencia as "
            "disciplinas: **grande concentra** (quer uma ou duas e despreza o "
            "resto), pequeno achata. A faixa útil cabe entre ~0,25 e ~3."
        ),
    )
    max_hours: int = Field(
        default=24, ge=1, description="W_a — carga horária máxima por período"
    )
    max_residence: int = Field(
        default=12,
        ge=1,
        le=40,
        description=(
            "períodos que o aluno tem para concluir, contados do ingresso. Quem chega "
            "ao fim do último sem fechar a grade é jubilado e sai da simulação. É "
            "também o tamanho da pré-população, porque a população só fica constante "
            "a partir dele"
        ),
    )

    warmup_periods: int | None = Field(
        default=None,
        ge=0,
        le=200,
        description=(
            "w — períodos de aquecimento, que rodam inteiros e ficam fora da "
            "medição. Nulo usa o piso, que é o prazo de jubilamento menos um, e "
            "põe a primeira coorte observada no primeiro período de população "
            "estável"
        ),
    )
    measured_cohorts: int = Field(
        default=1,
        ge=1,
        le=50,
        description=(
            "c — quantas coortes consecutivas são observadas, a partir do "
            "período seguinte ao aquecimento. As séries empilham-se pelo período "
            "local do aluno"
        ),
    )

    @property
    def warmup(self) -> int:
        """w, com o piso aplicado quando o cenário não o declara."""
        if self.warmup_periods is None:
            return default_warmup(max_residence=self.max_residence)
        return self.warmup_periods

    @property
    def periods(self) -> int:
        """|L|, derivado — ver `config.horizon_for_window`."""
        return horizon_for_window(
            max_residence=self.max_residence,
            warmup_periods=self.warmup,
            measured_cohorts=self.measured_cohorts,
        )
    rounds: int = Field(default=1, ge=1, le=10, description="|R| — rodadas por período")
    min_grade: float = Field(default=5.0, gt=0, le=10, description="n_apr")
    elective_hours: int = Field(
        default=0,
        ge=0,
        description="X — carga horária optativa exigida para concluir",
    )
    min_credits: int = Field(
        default=12, ge=1, description="C_min — orçamento mínimo do período"
    )
    max_credits: int | None = Field(
        default=30,
        ge=1,
        description="C_max — orçamento máximo do período; nulo desliga o teto",
    )
    allocation_time_limit_min: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Teto de tempo de uma alocação, em minutos; nulo desliga. A "
            "simulação que estourar o teto é descartada, e com ela a seed "
            "inteira, nos dois braços."
        ),
    )

    @model_validator(mode="after")
    def _warmup_reaches_steady_state(self) -> "ScenarioIn":
        piso = default_warmup(max_residence=self.max_residence)
        if self.warmup_periods is not None and self.warmup_periods < piso:
            raise ValueError(
                f"o aquecimento precisa de ao menos {piso} períodos para a "
                "universidade encher: com menos, a primeira coorte observada "
                "ingressa numa população que ainda está crescendo"
            )
        return self


class CompareRequest(ScenarioIn):
    """Um experimento entre os dois modelos sobre o mesmo cenário."""

    runs: int = Field(
        default=20,
        ge=1,
        le=MAX_RUNS,
        description=(
            "N — quantas simulações de cada mecanismo, com as seeds de 1 a N. "
            "São N × |arms| simulações no total, e a seed pareia os braços."
        ),
    )
    workers: int = Field(
        default=DEFAULT_WORKERS,
        ge=1,
        le=MAX_WORKERS,
        description=(
            "Quantas simulações rodam ao mesmo tempo. Cada uma pede uns 1,3 GB "
            "no cenário cheio e ocupa um núcleo, então o teto é a memória "
            "livre. 1 roda em linha."
        ),
    )
    arms: list[str] = Field(
        default_factory=lambda: [arm.key for arm in ARMS],
        min_length=1,
        description=(
            "Quais braços rodar. O padrão são os dois do trabalho — "
            "`ranking_greedy` (ordenação por CR) e `credits_return` (leilão "
            "com PLI, acúmulo e retorno). Rodar um só custa metade do tempo e "
            "serve para calibrar cenário; os painéis que comparam o ausente "
            "simplesmente não aparecem."
        ),
    )


class PlaygroundClassIn(BaseModel):
    name: str
    seats: int = Field(ge=0)
    hours: int = Field(gt=0)
    discipline: str | None = None


class PlaygroundStudentIn(BaseModel):
    id: str
    credits: int = Field(default=0, ge=0)
    cr: float = 0
    max_hours: int = Field(gt=0)
    utilities: dict[str, float]
    eligible: list[str]
    availability: int | None = Field(default=None, ge=0)
    selectivity: float = Field(default=0.0, ge=0)


class PlaygroundRequest(BaseModel):
    mechanism: Mechanism
    rounds: int = Field(ge=1, le=10)
    seed: int = 0
    approval_rate: float = Field(default=0.7, gt=0, lt=1)
    grade_sd: float = Field(default=2.0, gt=0)
    classes: list[PlaygroundClassIn]
    students: list[PlaygroundStudentIn]


class PlaygroundRoundStudentOut(BaseModel):
    id: str
    bids: dict[str, int]
    utilities: dict[str, float]
    won: list[str]
    remaining_hours: int
    remaining_credits: int | None


class PlaygroundRoundOut(BaseModel):
    number: int
    prices: dict[str, int] | None
    students: list[PlaygroundRoundStudentOut]


class PlaygroundGradeOut(BaseModel):
    student_id: str
    name: str
    grade: float


class PlaygroundClosingOut(BaseModel):
    student_id: str
    load: int | None
    retained: list[str]
    excluded: list[str]


class PlaygroundResponse(BaseModel):
    rounds: list[PlaygroundRoundOut]
    closing: list[PlaygroundClosingOut]
    grades: list[PlaygroundGradeOut]

