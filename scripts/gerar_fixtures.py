"""Gera as fixtures fictícias do provedor mock (determinístico).

Uso:  python scripts/gerar_fixtures.py  [--saida fixtures/mock]

Todos os perfis, nomes, e-mails e telefones são inventados. Os e-mails usam
o domínio reservado example.com e os telefones o DDD 00, que não existe.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

RNG = random.Random(2026)

SEEDS = [
    ("rafa_jungle_br", "Rafa Jungle", "Coach de jungle | LoL | ranqueada ao vivo toda noite", "Criador de jogos digitais", True),
    ("lu.adc.main", "Lu ADC", "Main ADC • builds e dicas de elo • duo com inscritos", "Criador de jogos digitais", False),
    ("elo_alto_cast", "Elo Alto Cast", "Podcast de League of Legends e cenário competitivo", "Podcast", True),
    ("duo_md10_oficial", "Duo MD10", "Campeonatos amadores md10 • inscrições na bio", "Organizador de eventos", False),
]

FIRST = ["ana", "bia", "caio", "duda", "enzo", "fe", "gabi", "heitor", "isa", "joao", "ka", "leo",
         "mari", "nina", "otto", "pedro", "rafa", "sofia", "theo", "vini", "yasmin", "zeca", "lara",
         "davi", "luna", "igor", "malu", "noah", "cecilia", "bento"]
SUFFIX = ["gamer", "plays", "br", "lol", "tv", "oficial", "xd", "zin", "_", "0", "99", "pro", "main"]

GAMER_BIOS = [
    "Main {role} | elo {elo} | bora de duo na ranqueada",
    "{role} main subindo de elo todo dia 🎮",
    "LoL desde a season 3 • main {role} • md10 toda sexta",
    "League of Legends | build nova toda semana | duo?",
    "Jogando ranqueada e testando build de {role}",
    "fã da riot • {role} • elo {elo} e subindo",
]
CASUAL_BIOS = [
    "estudante • games no fim de semana",
    "jogo lol às vezes com os amigos",
    "café, séries e um pouco de game",
    "dev de dia, {role} de noite",
    "curto jogos competitivos e música",
]
OTHER_BIOS = [
    "receitas fáceis para o dia a dia 🍰",
    "treino funcional e vida saudável",
    "mochilão pela América do Sul ✈️",
    "mãe de pet • dois gatos e um cachorro",
    "fotografia de rua em São Paulo",
    "plantas, vasos e jardinagem urbana 🌿",
    "moda sustentável e brechó",
]
GAMER_POSTS = [
    "nova build pra {role} nessa patch, testem!",
    "ranqueada de hoje: +3 de elo 🔥",
    "procuro duo {role} pra md10 no sábado",
    "clip da semana #lol",
    "jungle invadindo no nível 1 de novo...",
    "quem mais tá preso nesse elo? kkk",
    "riot, arruma esse matchmaking por favor",
    "league of legends 3h da manhã é outra coisa",
]
OTHER_POSTS = [
    "receita de bolo de cenoura com cobertura",
    "treino de perna concluído 💪",
    "pôr do sol em Floripa",
    "o gato dormiu no teclado de novo",
    "look do dia com peças de brechó",
    "muda nova de costela-de-adão",
]
ROLES = ["jungle", "adc", "mid", "top", "suporte"]
ELOS = ["ferro", "bronze", "prata", "ouro", "platina", "esmeralda", "diamante", "mestre"]
GAMER_CATS = ["Gamer", "Criador de jogos digitais", "Atleta de eSports", "Blog pessoal", None]
OTHER_CATS = ["Culinária", "Saúde e bem-estar", "Viagem", "Animais de estimação", "Fotógrafo", None]


def fill(template: str) -> str:
    return template.format(role=RNG.choice(ROLES), elo=RNG.choice(ELOS))


def make_username(used: set[str]) -> str:
    while True:
        name = RNG.choice(FIRST) + RNG.choice(["", ".", "_"]) + RNG.choice(SUFFIX) + str(RNG.randint(1, 999))
        if name not in used:
            used.add(name)
            return name


def contact(username: str, chance: float) -> tuple[str | None, str | None]:
    email = f"{username.replace('.', '_')}@example.com" if RNG.random() < chance else None
    phone = f"+55 00 9{RNG.randint(1000, 9999)}-{RNG.randint(1000, 9999)}" if RNG.random() < chance / 2 else None
    return email, phone


def profile(username: str, kind: str) -> dict:
    is_gamer = kind in ("core", "casual")
    if kind == "core":
        bio = fill(RNG.choice(GAMER_BIOS))
        posts_src, n_gamer = GAMER_POSTS, RNG.randint(3, 6)
        cat = RNG.choice(GAMER_CATS)
    elif kind == "casual":
        bio = fill(RNG.choice(CASUAL_BIOS))
        posts_src, n_gamer = GAMER_POSTS, RNG.randint(0, 2)
        cat = RNG.choice(GAMER_CATS + OTHER_CATS)
    else:
        bio = RNG.choice(OTHER_BIOS)
        posts_src, n_gamer = OTHER_POSTS, 0
        cat = RNG.choice(OTHER_CATS)

    posts = []
    for i in range(6):
        if i < n_gamer:
            caption = fill(RNG.choice(GAMER_POSTS))
        else:
            caption = RNG.choice(OTHER_POSTS if not is_gamer or i >= 4 else posts_src)
            caption = fill(caption) if "{" in caption else caption
        posts.append({
            "post_id": f"{username}-{i}",
            "caption": caption,
            "likes": RNG.randint(3, 900),
            "comments": RNG.randint(0, 60),
        })

    followers = int(RNG.lognormvariate(6.2, 1.1))
    email, phone = contact(username, 0.35 if kind == "core" else 0.2)
    return {
        "username": username,
        "display_name": username.split(".")[0].split("_")[0].rstrip("0123456789").title() or username,
        "bio": bio,
        "followers": followers,
        "following": RNG.randint(40, 1500),
        "posts_count": RNG.randint(6, 400),
        "is_private": False,
        "is_verified": followers > 5000 and RNG.random() < 0.5,
        "category": cat,
        "external_url": f"https://example.com/{username}" if RNG.random() < 0.25 else None,
        "public_email": email,
        "public_phone": phone,
        "status": "ativa",
        "posts": posts,
    }


def main(out: Path) -> None:
    used: set[str] = set()
    perfis: list[dict] = []
    for username, display, bio, cat, verified in SEEDS:
        used.add(username)
        p = profile(username, "core")
        p.update(display_name=display, bio=bio, category=cat, is_verified=verified,
                 followers=RNG.randint(40_000, 250_000), public_email=f"contato_{username.replace('.', '_')}@example.com")
        perfis.append(p)

    groups = {"core": 60, "casual": 40, "other": 50}
    members: dict[str, list[str]] = {}
    for kind, n in groups.items():
        members[kind] = []
        for _ in range(n):
            u = make_username(used)
            members[kind].append(u)
            perfis.append(profile(u, kind))

    by_name = {p["username"]: p for p in perfis}
    # privados e desativados (em todos os grupos)
    for u in RNG.sample(members["core"], 6) + RNG.sample(members["casual"], 5) + RNG.sample(members["other"], 4):
        by_name[u]["is_private"] = True
        by_name[u]["status"] = "privada"
    for u in RNG.sample(members["core"], 3) + RNG.sample(members["other"], 4):
        by_name[u]["status"] = "desativada"
        by_name[u]["is_private"] = False
    # falhas simuladas, para mostrar a robustez
    healthy_core = [u for u in members["core"] if by_name[u]["status"] == "ativa"]
    for u in healthy_core[:2]:
        by_name[u]["_falha"] = "transitoria_1x"
    by_name[members["casual"][0]]["_falha"] = "permanente"

    seed_names = [s[0] for s in SEEDS]
    seguidores = {s: [] for s in seed_names}
    engajamento = {s: [] for s in seed_names}
    for kind, (p_follow, p_engage) in {"core": (0.7, 0.45), "casual": (0.35, 0.15), "other": (0.08, 0.03)}.items():
        for u in members[kind]:
            for s in seed_names:
                if RNG.random() < p_follow:
                    seguidores[s].append(u)
                if RNG.random() < p_engage:
                    post = f"{s}-{RNG.randint(0, 5)}"
                    kind_eng = RNG.choice(["curtida", "curtida", "comentario"])
                    text = fill(RNG.choice(["boa {role}!", "build top", "bora duo?", "que jogada", "salvei a build"])) if kind_eng == "comentario" else ""
                    engajamento[s].append({"username": u, "kind": kind_eng, "post_id": post, "text": text})
    # seguidores que não existem mais na fonte (dedupe/erro de "não encontrado")
    seguidores[seed_names[0]].extend(["perfil_apagado_123", "conta_removida_77"])

    out.mkdir(parents=True, exist_ok=True)
    (out / "perfis.json").write_text(json.dumps({"perfis": perfis}, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "grafo.json").write_text(json.dumps({"seguidores": seguidores, "engajamento": engajamento},
                                               ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(perfis)} perfis e grafo de {len(seed_names)} sementes gravados em {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida", default=str(Path(__file__).resolve().parents[1] / "fixtures" / "mock"))
    main(Path(ap.parse_args().saida))
