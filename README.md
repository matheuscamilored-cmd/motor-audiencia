# Motor de Audiência

Descobre perfis públicos que combinam com uma **persona de cliente**,
enriquece cada um com os campos públicos, dá uma **nota de 0 a 100** e
exporta uma lista ordenada em **CSV** e **JSON**.

A coleta fica atrás de um **adaptador**. Este projeto traz só o provedor
simulado (`mock`), com 154 perfis fictícios: tudo roda **sem rede**.

```
persona.yaml ─▶ seed ─▶ collect ─▶ enrich ─▶ score ─▶ filter ─▶ export ─▶ CSV / JSON
                  └──────── SourceAdapter ────────┘        SQLite (dedupe + retomada)
```

---

## Instalação

Python 3.10 ou mais novo.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

`rich` é opcional: sem ele a saída vira texto simples.

---

## Uso rápido

Simular, sem gravar nada:

```bash
python run.py --persona personas/exemplo_games.yaml --dry-run
```

Rodar de verdade (grava `data/motor.db` e os arquivos em `saida/`):

```bash
python run.py --persona personas/exemplo_games.yaml
```

Continuar uma execução que parou:

```bash
python run.py --persona personas/exemplo_games.yaml --resume
```

### Opções

| Opção | O que faz |
| --- | --- |
| `--persona ARQ` | Persona em YAML. **Obrigatória.** |
| `--min-score N` | Corte de 0 a 100. Padrão: `score_minimo` da persona. |
| `--max-seeds N` | Usa só as N primeiras sementes. |
| `--limit N` | Enriquece no máximo N perfis nesta execução. |
| `--export csv\|json\|both` | Formato da saída. Padrão: `both`. |
| `--resume` | Continua a última execução interrompida desta persona. |
| `--dry-run` | Faz tudo em memória. Não grava banco nem arquivos. |

Avançadas: `--fonte`, `--fonte-opt CHAVE=VALOR`, `--db`, `--saida`,
`--log-dir`, `--checkpoint N`, `--tentativas N`, `--jitter MIN MAX`,
`--esquecer USERNAME`, `--texto`, `--verbose`. Veja `python run.py --help`.

### Códigos de saída

| Código | Significado |
| --- | --- |
| 0 | Concluída |
| 2 | Entrada inválida (persona, opção) |
| 3 | Pausada; dá para retomar com `--resume` |
| 4 | Outra execução está rodando no mesmo banco |
| 1 | Falha inesperada (detalhes no log) |

---

## A persona

Veja `personas/exemplo_games.yaml`, comentado linha a linha.

| Campo | Para que serve |
| --- | --- |
| `nome`, `descricao` | Identificação. |
| `palavras_chave` | Termos de interesse. Sem acento e sem caixa; `#lol` = `lol`; frases valem inteiras; só palavra inteira (`elo` não bate em `elogio`). |
| `sementes` | Perfis de referência de onde saem os candidatos. |
| `categorias_alvo` | Categorias de perfil que contam pontos. |
| `pesos` | Peso de cada sinal. |
| `saturacao` | Quantos acertos já valem a nota cheia do sinal. |
| `score_minimo` | Corte padrão. |
| `filtro` | `remover_privados`, `remover_desativados`. |
| `privacidade.coletar_contato` | `false` = não grava e-mail nem telefone. |
| `coleta` | Limites por perfil e por semente. |

### Como a nota é calculada

Cinco sinais:

| Sinal | O que conta |
| --- | --- |
| `palavras_bio` | Termos **distintos** na bio e no nome exibido |
| `palavras_posts` | **Ocorrências** dos termos nas legendas recentes |
| `engajamento` | Curtidas e comentários nas publicações das sementes |
| `intersecao_sementes` | Quantas sementes a pessoa segue |
| `categoria` | Categoria do perfil está em `categorias_alvo` |

```
componente = min(acertos / saturacao, 1)
nota       = 100 × Σ(peso × componente) / Σ(pesos)
```

Exemplo com a persona de games: bio `main jungle | elo ouro` (3 termos, cheio:
30), 2 termos nas legendas (2/6 × 20 = 6,7), 1 engajamento (1/3 × 20 = 6,7),
segue 2 sementes (2/3 × 20 = 13,3), categoria Gamer (10). **Nota 66,7.**

Pontuar não chama a fonte. Mudou o `--min-score`? Rode de novo: nada é
coletado outra vez, só refiltrado e reexportado.

---

## O que sai

`saida/<persona>_exec<N>_<data>.csv` e `.json`, ordenados por nota (maior
primeiro), depois seguidores, depois username.

Campos: `username`, `nome_exibido`, `bio`, `seguidores`, `seguindo`,
`total_posts`, `conta_privada`, `verificada`, `categoria`, `link_externo`,
`email_publico`, `telefone_publico`, `sinais` (termo e quantidade), `score`,
`origem` (`engajamento`, `intersecao` ou os dois), `sementes_relacionadas`,
`data_coleta`, `status`, `status_conta`, `fonte`.

- CSV em UTF-8 com BOM (abre certo no Excel). Texto que começa com `=`, `+`,
  `-` ou `@` ganha um `'` na frente para não virar fórmula na planilha.
- JSON com `persona`, `gerado_em`, `total`, `campos` e `leads`, com números
  e booleanos em tipo nativo.

---

## Robustez

| Problema | Resposta |
| --- | --- |
| Limite de uso da fonte | Atraso aleatório (jitter) antes de cada chamada, no ritmo que o adaptador declara; espera o `retry_after` quando a fonte pede |
| Queda de conexão | Backoff exponencial com jitter (1 s, 2 s, 4 s… até 120 s), 5 tentativas |
| Erro em um perfil | Capturado; o lead fica `erro` e o lote segue. Nova tentativa nas próximas execuções, até 3 no total |
| Fonte fora do ar | 15 falhas seguidas param a execução (disjuntor) |
| Verificação humana exigida | Para na hora, salva tudo e pede `--resume` depois. **Nunca tenta contornar** |
| Queda no meio / Ctrl+C | Cada lead é gravado na hora; checkpoint a cada 25 registros; `--resume` continua |
| Duas execuções juntas | Lock por PID (`data/motor.lock`); lock de processo morto é liberado sozinho |
| Rastreabilidade | Log com data e hora em `logs/motor_AAAAMMDD.log` |

**Dedupe:** chave única `persona:fonte:username`. A mesma pessoa vinda de
várias sementes ou de várias execuções é um lead só.
**Retomada:** lead já enriquecido nunca volta para a fonte.

Para ver a robustez funcionando no mock:

```bash
# quedas e limites aleatórios
python run.py --persona personas/exemplo_games.yaml --dry-run --fonte-opt taxa_falha=0.1 --fonte-opt taxa_limite=0.05
# a fonte "pede verificação" depois de 60 chamadas; depois retome
python run.py --persona personas/exemplo_games.yaml --fonte-opt verificacao_apos=60
python run.py --persona personas/exemplo_games.yaml --resume
```

---

## Testes

```bash
python -m pytest
```

37 testes, sem rede (os testes bloqueiam qualquer conexão). Cobrem: nota
correta por persona (calculada à mão), dedupe, retomada (verificação e Ctrl+C),
exportação (CSV e JSON válidos e ordenados, fórmula neutralizada), falha de
adaptador (backoff, captura por item, disjuntor), lock por PID, CLI e a regra
de que só `motor/adapters/` conhece a fonte.

---

## Como implementar um adaptador real

O contrato completo está em [`docs/ADAPTER.md`](docs/ADAPTER.md). Em resumo:

1. Crie `motor/adapters/minha_fonte.py` com uma classe que herda de
   `SourceAdapter`:

   ```python
   from .base import (SourceAdapter, PublicProfile, Post, Engagement, Pacing,
                      RateLimitedError, TransientError, ProfileNotFoundError,
                      VerificationRequiredError, AdapterError)

   class MinhaFonteAdapter(SourceAdapter):
       name = "minha_fonte"

       def __init__(self, **opts):
           self.token = os.environ["MINHA_FONTE_TOKEN"]   # nunca no código

       @property
       def pacing(self):
           return Pacing(2.0, 5.0)                        # limite da fonte

       def get_profile(self, username): ...               # -> PublicProfile
       def get_recent_posts(self, username, limit=12): ...# -> list[Post]
       def iter_engagers(self, username, max_posts=12, limit=500): ...
       def iter_followers(self, username, limit=1000): ...
   ```

2. Traduza cada falha para o erro certo (`RateLimitedError`,
   `TransientError`, `ProfileNotFoundError`, `VerificationRequiredError`,
   `AdapterError`). O motor cuida de repetir, esperar e parar.
3. Registre em `REGISTRY` (`motor/adapters/__init__.py`) e rode com
   `--fonte minha_fonte`.
4. Escreva testes com respostas gravadas e rode `--limit 5` antes do lote.

Nenhum outro arquivo muda.

---

## Dados pessoais (LGPD)

Dado público continua sendo dado pessoal (LGPD, art. 7º, §§ 3º e 4º). Antes
de usar com pessoas reais:

- Defina a finalidade e a base legal (em geral, legítimo interesse, art. 7º,
  IX, com o teste de balanceamento do art. 10) e registre.
- Colete só o necessário: `privacidade.coletar_contato: false` desliga e-mail
  e telefone.
- Atenda pedidos de eliminação: `python run.py --esquecer USERNAME`.
- Defina por quanto tempo guarda `data/` e `saida/`, e proteja essas pastas.
- O primeiro contato com o lead precisa dizer de onde veio o dado e como sair
  da lista.

---

## Estrutura

```
motor-audiencia/
├── run.py                      # ponto de entrada
├── motor/
│   ├── adapters/               # ÚNICO lugar que conhece a fonte
│   │   ├── base.py             # SourceAdapter, tipos e erros (o contrato)
│   │   ├── __init__.py         # registro + create_adapter()
│   │   └── mock.py             # provedor simulado (fixtures JSON)
│   ├── pipeline/               # 6 estágios independentes
│   │   ├── context.py  seed.py  collect.py  enrich.py
│   │   └── score.py  filter.py  export.py
│   ├── persona.py              # carga e validação do YAML
│   ├── storage.py              # SQLite: runs + leads, dedupe, retomada
│   ├── resilience.py           # jitter e backoff
│   ├── lock.py                 # lock por PID
│   ├── logsetup.py             # log com data e hora
│   ├── runner.py               # orquestra uma execução
│   ├── ui.py                   # interface de terminal (rich ou texto)
│   └── cli.py                  # argumentos
├── personas/exemplo_games.yaml
├── fixtures/mock/              # perfis.json, grafo.json (fictícios)
├── scripts/gerar_fixtures.py   # regenera as fixtures (determinístico)
├── docs/ADAPTER.md             # contrato do adaptador
└── tests/                      # pytest, sem rede
```
