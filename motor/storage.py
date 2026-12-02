"""Persistência em SQLite: tabela de execuções (runs) e de leads.

Dedupe: cada lead tem uma chave única `persona:fonte:username`.
Retomada: o enriquecimento só pega leads em `etapa='coletado'` (ou `erro`
com tentativas restantes); lead `enriquecido` nunca volta para a fonte.
Cada lead é gravado na hora (commit por item), então uma queda perde no
máximo a chamada em andamento.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    persona             TEXT NOT NULL,
    persona_fingerprint TEXT,
    fonte               TEXT NOT NULL,
    pid                 INTEGER,
    iniciada_em         TEXT NOT NULL,
    finalizada_em       TEXT,
    status              TEXT NOT NULL,          -- em_andamento | concluida | interrompida | falhou
    estagio             TEXT,                   -- último estágio concluído
    checkpoint          INTEGER NOT NULL DEFAULT 0,
    parametros          TEXT,
    estatisticas        TEXT,
    mensagem            TEXT
);

CREATE TABLE IF NOT EXISTS leads (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    chave               TEXT NOT NULL UNIQUE,   -- persona:fonte:username
    persona             TEXT NOT NULL,
    fonte               TEXT NOT NULL,
    username            TEXT NOT NULL,
    nome_exibido        TEXT,
    bio                 TEXT,
    seguidores          INTEGER,
    seguindo            INTEGER,
    total_posts         INTEGER,
    conta_privada       INTEGER,
    verificada          INTEGER,
    categoria           TEXT,
    link_externo        TEXT,
    email_publico       TEXT,
    telefone_publico    TEXT,
    status_conta        TEXT,                   -- ativa | privada | desativada
    legendas            TEXT,                   -- json: legendas recentes (para pontuar sem nova coleta)
    sementes_seguidas   TEXT,                   -- json: lista de sementes que a pessoa segue
    engajamentos        INTEGER NOT NULL DEFAULT 0,
    sementes_engajadas  TEXT,                   -- json
    origem              TEXT,
    sinais              TEXT,                   -- json: {termo: quantidade}
    score               REAL,
    etapa               TEXT NOT NULL,          -- coletado | enriquecido | erro
    status              TEXT NOT NULL DEFAULT 'pendente',  -- pendente | aprovado | descartado
    motivo              TEXT,
    tentativas          INTEGER NOT NULL DEFAULT 0,
    ultimo_erro         TEXT,
    run_coleta          INTEGER REFERENCES runs(id),
    run_enriquecimento  INTEGER REFERENCES runs(id),
    coletado_em         TEXT,
    enriquecido_em      TEXT,
    atualizado_em       TEXT
);

CREATE INDEX IF NOT EXISTS ix_leads_persona_etapa ON leads(persona, fonte, etapa);
CREATE INDEX IF NOT EXISTS ix_leads_persona_status ON leads(persona, status, score);
"""


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def lead_key(persona: str, fonte: str, username: str) -> str:
    return f"{persona}:{fonte}:{username.strip().lstrip('@').lower()}"


class Storage:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
            self.conn.execute("PRAGMA synchronous = NORMAL")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    # ================================================================ runs
    def start_run(self, persona: str, fingerprint: str, fonte: str, pid: int, params: dict) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO runs (persona, persona_fingerprint, fonte, pid, iniciada_em, status, parametros)"
                " VALUES (?, ?, ?, ?, ?, 'em_andamento', ?)",
                (persona, fingerprint, fonte, pid, now(), json.dumps(params, ensure_ascii=False)),
            )
        return int(cur.lastrowid)

    def resume_run(self, run_id: int, pid: int) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE runs SET status='em_andamento', pid=?, finalizada_em=NULL, mensagem=NULL WHERE id=?",
                (pid, run_id),
            )

    def set_stage(self, run_id: int, stage: str) -> None:
        with self.conn:
            self.conn.execute("UPDATE runs SET estagio=? WHERE id=?", (stage, run_id))

    def checkpoint(self, run_id: int, processed: int, stats: dict) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE runs SET checkpoint=?, estatisticas=? WHERE id=?",
                (processed, json.dumps(stats, ensure_ascii=False), run_id),
            )
        if self.path != ":memory:":
            self.conn.execute("PRAGMA wal_checkpoint(PASSIVE)")

    def finish_run(self, run_id: int, status: str, stats: dict, message: str | None = None) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE runs SET status=?, finalizada_em=?, estatisticas=?, mensagem=? WHERE id=?",
                (status, now(), json.dumps(stats, ensure_ascii=False), message, run_id),
            )

    def get_run(self, run_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()

    def last_unfinished_run(self, persona: str, fonte: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM runs WHERE persona=? AND fonte=? AND status IN ('interrompida','em_andamento','falhou')"
            " ORDER BY id DESC LIMIT 1",
            (persona, fonte),
        ).fetchone()

    # =============================================================== leads
    def upsert_candidates(self, persona: str, fonte: str, candidates: Iterable, run_id: int) -> tuple[int, int]:
        """Grava candidatos. Devolve (novos, já_existentes). Nunca mexe na etapa de quem já existe."""
        new = existing = 0
        ts = now()
        with self.conn:
            for c in candidates:
                key = lead_key(persona, fonte, c.username)
                cur = self.conn.execute(
                    "INSERT INTO leads (chave, persona, fonte, username, sementes_seguidas, engajamentos,"
                    " sementes_engajadas, origem, etapa, run_coleta, coletado_em, atualizado_em)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'coletado', ?, ?, ?)"
                    " ON CONFLICT(chave) DO NOTHING",
                    (key, persona, fonte, c.username.lower(), json.dumps(sorted(c.seeds_followed)),
                     c.engagements, json.dumps(sorted(c.seeds_engaged)), c.origin, run_id, ts, ts),
                )
                if cur.rowcount:
                    new += 1
                else:
                    existing += 1
                    # metadado de coleta é atualizado; dados enriquecidos não
                    self.conn.execute(
                        "UPDATE leads SET sementes_seguidas=?, engajamentos=?, sementes_engajadas=?, origem=?,"
                        " atualizado_em=? WHERE chave=?",
                        (json.dumps(sorted(c.seeds_followed)), c.engagements,
                         json.dumps(sorted(c.seeds_engaged)), c.origin, ts, key),
                    )
        return new, existing

    def pending_enrichment(self, persona: str, fonte: str, max_attempts: int, limit: int | None = None) -> list[sqlite3.Row]:
        sql = (
            "SELECT * FROM leads WHERE persona=? AND fonte=?"
            " AND (etapa='coletado' OR (etapa='erro' AND tentativas < ?))"
            " ORDER BY (json_array_length(sementes_seguidas) + engajamentos) DESC, id"
        )
        params: list = [persona, fonte, max_attempts]
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        return self.conn.execute(sql, params).fetchall()

    def save_enrichment(self, key: str, profile, captions: list[str], run_id: int, keep_contact: bool) -> None:
        p = asdict(profile)
        ts = now()
        with self.conn:
            self.conn.execute(
                "UPDATE leads SET nome_exibido=?, bio=?, seguidores=?, seguindo=?, total_posts=?, conta_privada=?,"
                " verificada=?, categoria=?, link_externo=?, email_publico=?, telefone_publico=?, status_conta=?,"
                " legendas=?, etapa='enriquecido', ultimo_erro=NULL, run_enriquecimento=?, enriquecido_em=?,"
                " atualizado_em=? WHERE chave=? AND etapa!='enriquecido'",
                (p["display_name"], p["bio"], p["followers"], p["following"], p["posts_count"],
                 int(p["is_private"]), int(p["is_verified"]), p["category"], p["external_url"],
                 p["public_email"] if keep_contact else None, p["public_phone"] if keep_contact else None,
                 p["status"], json.dumps(captions, ensure_ascii=False), run_id, ts, ts, key),
            )

    def mark_deactivated(self, key: str, run_id: int, reason: str) -> None:
        ts = now()
        with self.conn:
            self.conn.execute(
                "UPDATE leads SET status_conta='desativada', etapa='enriquecido', ultimo_erro=?, legendas='[]',"
                " run_enriquecimento=?, enriquecido_em=?, atualizado_em=? WHERE chave=?",
                (reason, run_id, ts, ts, key),
            )

    def mark_error(self, key: str, error: str) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE leads SET etapa='erro', tentativas=tentativas+1, ultimo_erro=?, atualizado_em=? WHERE chave=?",
                (error[:500], now(), key),
            )

    def enriched(self, persona: str, fonte: str | None = None) -> list[sqlite3.Row]:
        sql = "SELECT * FROM leads WHERE persona=? AND etapa='enriquecido'"
        params: list = [persona]
        if fonte:
            sql += " AND fonte=?"
            params.append(fonte)
        return self.conn.execute(sql, params).fetchall()

    def save_scores(self, rows: list[tuple[str, float, dict]]) -> None:
        with self.conn:
            self.conn.executemany(
                "UPDATE leads SET score=?, sinais=?, atualizado_em=? WHERE chave=?",
                [(score, json.dumps(signals, ensure_ascii=False), now(), key) for key, score, signals in rows],
            )

    def save_filter(self, rows: list[tuple[str, str, str | None]]) -> None:
        with self.conn:
            self.conn.executemany(
                "UPDATE leads SET status=?, motivo=?, atualizado_em=? WHERE chave=?",
                [(status, reason, now(), key) for key, status, reason in rows],
            )

    def approved(self, persona: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM leads WHERE persona=? AND status='aprovado'"
            " ORDER BY score DESC, seguidores DESC, username ASC",
            (persona,),
        ).fetchall()

    def counts(self, persona: str) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT etapa, status, COUNT(*) n FROM leads WHERE persona=? GROUP BY etapa, status", (persona,)
        ).fetchall()
        out: dict[str, int] = {}
        for r in rows:
            out[r["etapa"]] = out.get(r["etapa"], 0) + r["n"]
            out[r["status"]] = out.get(r["status"], 0) + r["n"]
        return out

    def forget(self, username: str) -> int:
        """Direito de eliminação (LGPD, art. 18): apaga o titular de todas as personas."""
        with self.conn:
            cur = self.conn.execute("DELETE FROM leads WHERE username=?", (username.strip().lstrip("@").lower(),))
        return cur.rowcount
