# Contrato do adaptador de fonte (`SourceAdapter`)

Este documento é o contrato exato que um adaptador real precisa cumprir para
ser plugado no motor. O código de referência é `motor/adapters/base.py`; o
provedor simulado (`motor/adapters/mock.py`) é uma implementação completa.

O motor nunca sabe qual é a fonte. Ele só conversa com um objeto que cumpre
esta interface e só vê os tipos definidos em `base.py`. Tudo o que é
específico de uma fonte (endereços, autenticação, formato das respostas,
paginação, limites) fica dentro do adaptador.

---

## 1. Visão geral

```
motor (seed → collect → enrich → score → filter → export)
   │  chama só métodos do SourceAdapter
   ▼
SourceAdapter  ← você implementa
   │  fala com a fonte do jeito que ela permite
   ▼
fonte de perfis públicos
```

| O motor faz | O adaptador faz |
| --- | --- |
| ritmo entre chamadas (jitter), repetição com backoff, disjuntor | traduz a resposta da fonte para os tipos do contrato |
| dedupe, retomada, checkpoint, lock, log | sinaliza cada situação com o erro certo |
| pontuação, filtro, exportação | informa o ritmo recomendado (`pacing`) |

---

## 2. Registro

Duas formas, sem mexer no resto do motor:

1. Adicione uma linha em `REGISTRY` (`motor/adapters/__init__.py`):
   ```python
   REGISTRY = {"mock": "motor.adapters.mock:MockAdapter",
               "minha_fonte": "motor.adapters.minha_fonte:MinhaFonteAdapter"}
   ```
   e rode `python run.py --persona ... --fonte minha_fonte`.
2. Ou passe o caminho completo: `--fonte meu_pacote.modulo:MinhaClasse`.

Opções do adaptador chegam pelo construtor, como texto:
`--fonte-opt chave=valor` (pode repetir) vira `MinhaClasse(chave="valor")`.
Converta os tipos no construtor. **Credenciais não entram por `--fonte-opt`**
(ficariam no histórico do terminal): leia de variável de ambiente ou de um
arquivo fora do repositório.

---

## 3. Atributos

| Atributo | Tipo | Regra |
| --- | --- | --- |
| `name` | `str` | Curto, estável, minúsculo (`"minha_fonte"`). Entra na chave de dedupe `persona:fonte:username`; trocar o nome faz os leads parecerem novos. |
| `pacing` | `Pacing(min_delay, max_delay)` | Atraso em segundos que o motor sorteia antes de **cada** chamada. Use o limite de uso documentado da fonte. Padrão: 1 a 3 s. O usuário pode sobrescrever com `--jitter`. |

---

## 4. Métodos

Todos os métodos são síncronos. Cada chamada de método conta como **uma**
chamada para o ritmo e para a repetição: se a fonte pagina, o adaptador pagina
por dentro e devolve o resultado do método inteiro.

### `get_profile(username: str) -> PublicProfile`

Todos os campos publicamente visíveis do perfil.

| Campo | Tipo | Observação |
| --- | --- | --- |
| `username` | `str` | Como a fonte grafa. O motor compara em minúsculas. |
| `display_name` | `str \| None` | Nome exibido. |
| `bio` | `str \| None` | Texto da bio, sem HTML. |
| `followers` | `int \| None` | Seguidores. `None` se a fonte esconder. |
| `following` | `int \| None` | Seguindo. |
| `posts_count` | `int \| None` | Total de publicações. |
| `is_private` | `bool` | Conta fechada. |
| `is_verified` | `bool` | Selo de verificação. |
| `category` | `str \| None` | Categoria declarada no perfil. |
| `external_url` | `str \| None` | Link público da bio. |
| `public_email` | `str \| None` | **Só** se o próprio titular exibe publicamente. |
| `public_phone` | `str \| None` | **Só** se o próprio titular exibe publicamente. |
| `status` | `"ativa" \| "privada" \| "desativada"` | `privada` quando `is_private`. |

Regras:
- Campo que a fonte não mostra é `None`. Nunca invente, nunca deduza.
- Perfil privado **não** é erro: devolva o que é público (nome, bio,
  contagens) com `is_private=True`.
- Perfil inexistente, removido ou desativado: levante `ProfileNotFoundError`.

### `get_recent_posts(username: str, limit: int = 12) -> list[Post]`

Publicações públicas mais recentes, da mais nova para a mais antiga, até
`limit`. `Post(post_id: str, caption: str, likes: int|None, comments: int|None)`.
Perfil privado: lista vazia (não é erro). As legendas são o que alimenta o
sinal `palavras_posts`.

### `iter_engagers(username, max_posts=12, limit=500) -> Iterator[Engagement]`

Quem interagiu publicamente com as `max_posts` publicações mais recentes da
semente, até `limit` interações.
`Engagement(username: str, kind: "curtida"|"comentario", post_id: str, text: str)`.
Repetições são esperadas (a mesma pessoa em vários posts): **não** deduplique,
o motor conta cada uma como engajamento.

### `iter_followers(username, limit=1000) -> Iterator[str]`

Usernames de seguidores públicos da semente, até `limit`. A ordem não importa.
O motor cruza as listas das sementes (interseção) e deduplica.

> Os dois iteradores são consumidos inteiros dentro de uma repetição: se
> falharem no meio, o motor chama o método de novo do começo. Por isso eles
> não podem ter efeito colateral.

### `close() -> None` (opcional)

Libera sessões e arquivos. O motor chama no fim, com sucesso ou falha.

---

## 5. Erros — o adaptador sinaliza, o motor decide

Use **exatamente** estas classes (`motor.adapters`). Exceção de outra classe
vira falha inesperada e encerra a execução como `falhou`.

| Situação na fonte | Levante | O que o motor faz |
| --- | --- | --- |
| Pediu para desacelerar (limite de uso) | `RateLimitedError(msg, retry_after=segundos\|None)` | Espera `retry_after` (ou backoff) e repete |
| Queda de conexão, timeout, erro 5xx | `TransientError` | Backoff exponencial com jitter e repete (padrão 5 tentativas) |
| Perfil não existe ou foi desativado | `ProfileNotFoundError` | Não repete; grava `status_conta=desativada` |
| Exigiu verificação humana / desafio | `VerificationRequiredError` | **Não repete e não contorna.** Salva o checkpoint, encerra como `interrompida`; a pessoa resolve e roda `--resume` |
| Qualquer outro erro definitivo do item (resposta inválida, 4xx) | `AdapterError` | Não repete; o lead fica `erro`, o lote continua, nova tentativa na próxima execução (até 3 no total) |

Regras:
- Erro de um item nunca derruba o lote: é para isso que o motor captura cada
  item. Se 15 itens seguidos falharem, o disjuntor para a execução para não
  martelar uma fonte fora do ar.
- Mensagens de erro vão para o log: não coloque nelas token, cookie ou senha.

---

## 6. Obrigações de conduta

O adaptador real **deve**:
1. Usar só acesso autorizado pela fonte (interface oficial, credenciais
   próprias) e respeitar os termos de uso dela.
2. Coletar só o que é **publicamente visível**. Nada atrás de login de
   terceiro, nada de conta privada além do cabeçalho público.
3. Respeitar o limite de uso: `pacing` realista e `RateLimitedError` sempre
   que a fonte pedir para desacelerar.
4. **Nunca** contornar verificação humana, bloqueio ou limite (sem troca de
   identidade, rotação de IP, quebra de desafio ou disfarce de cliente).
   Verificação exigida = `VerificationRequiredError`, e a execução para.
5. Não guardar credenciais no código nem no repositório.

---

## 7. Garantias que o motor dá ao adaptador

- Uma única execução por banco por vez (lock por PID).
- Um perfil já enriquecido nunca é pedido de novo para a mesma persona.
- `get_profile` é chamado no máximo uma vez por perfil por execução, mais as
  repetições de erro passageiro.
- Chamadas sempre sequenciais (sem concorrência), com o atraso de `pacing`
  antes de cada uma.
- `close()` é chamado no fim.

---

## 8. Checklist de aceite de um adaptador novo

- [ ] Herda de `SourceAdapter` e implementa os 4 métodos abstratos.
- [ ] `name` curto e estável; `pacing` dentro do limite da fonte.
- [ ] Campos ausentes são `None`; privado não é erro; inexistente é `ProfileNotFoundError`.
- [ ] Cada situação de falha mapeada para a classe de erro da seção 5.
- [ ] Iteradores sem efeito colateral (podem ser chamados de novo).
- [ ] Nenhuma credencial em código, log ou `--fonte-opt`.
- [ ] Testes próprios com respostas gravadas (sem rede), cobrindo: perfil
      completo, privado, inexistente, limite de uso, queda, verificação.
- [ ] `python -m pytest` continua passando.
- [ ] Rodou `python run.py --persona ... --fonte <nome> --limit 5` e conferiu
      o CSV na mão.
