"""Testes do endpoint /api/projetos/:id/metricas (agregação por projeto)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from mmb_logger.db import get_conn, upsert_ciclo, upsert_epico, upsert_projeto


def _seed_projeto(conn, projeto_id: str = "mmb-cockpit") -> None:
    upsert_projeto(
        conn,
        id=projeto_id,
        slug=projeto_id,
        name=projeto_id,
        path=f"/x/{projeto_id}",
        created_at="2026-01-01T00:00:00Z",
    )


def _seed_epico(conn, epico_id: str = "ep1") -> None:
    upsert_epico(
        conn,
        id=epico_id,
        slug=epico_id,
        started_at="2026-01-01T00:00:00Z",
        intencao="x",
    )


def _seed_ciclo(
    conn,
    *,
    cid: str,
    project: str,
    planner_invoked_at: str,
    status: str,
    closed_complete_at: str | None = None,
    cost_usd: float | None = None,
    abort_origin: str | None = None,
    epico_id: str = "ep1",
) -> None:
    upsert_ciclo(
        conn,
        id=cid,
        epico_id=epico_id,
        project=project,
        planner_invoked_at=planner_invoked_at,
        status="iniciado",
        instruction="i",
    )
    sets = ["status = ?"]
    params: list = [status]
    if closed_complete_at is not None:
        sets.append("closed_complete_at = ?")
        params.append(closed_complete_at)
    if cost_usd is not None:
        sets.append("cost_usd = ?")
        params.append(cost_usd)
    if abort_origin is not None:
        sets.append("abort_origin = ?")
        params.append(abort_origin)
    params.append(cid)
    conn.execute(f"UPDATE ciclos SET {', '.join(sets)} WHERE id = ?", params)


def test_projeto_inexistente_retorna_404(client: TestClient) -> None:
    r = client.get("/api/projetos/nao-existe/metricas")
    assert r.status_code == 404


def test_projeto_sem_ciclos(client: TestClient, db_path: Path) -> None:
    with get_conn(db_path) as conn:
        _seed_projeto(conn, "mmb-cockpit")

    r = client.get("/api/projetos/mmb-cockpit/metricas")
    assert r.status_code == 200
    body = r.json()
    assert body == {
        "projeto_id": "mmb-cockpit",
        "custo_total_usd": 0.0,
        "ciclos_count": 0,
        "status_breakdown": {},
        "abort_breakdown": {},
        "tempo_medio_ciclo_segundos": None,
    }


def test_projeto_com_ciclos_mistos(client: TestClient, db_path: Path) -> None:
    with get_conn(db_path) as conn:
        _seed_projeto(conn, "mmb-cockpit")
        _seed_projeto(conn, "mmb-aquarium")  # outro projeto pra confirmar isolamento
        _seed_epico(conn)

        # 2 completos com durações conhecidas: 60s e 120s → média 90s
        _seed_ciclo(
            conn,
            cid="c1",
            project="mmb-cockpit",
            planner_invoked_at="2026-05-10T10:00:00Z",
            status="completo",
            closed_complete_at="2026-05-10T10:01:00Z",  # +60s
            cost_usd=1.0,
        )
        _seed_ciclo(
            conn,
            cid="c2",
            project="mmb-cockpit",
            planner_invoked_at="2026-05-10T11:00:00Z",
            status="completo",
            closed_complete_at="2026-05-10T11:02:00Z",  # +120s
            cost_usd=2.5,
        )
        # 1 abortado (heartbeat)
        _seed_ciclo(
            conn,
            cid="c3",
            project="mmb-cockpit",
            planner_invoked_at="2026-05-11T09:00:00Z",
            status="abortado",
            abort_origin="heartbeat",
            cost_usd=0.5,
        )
        # 1 abortado (manual)
        _seed_ciclo(
            conn,
            cid="c4",
            project="mmb-cockpit",
            planner_invoked_at="2026-05-11T10:00:00Z",
            status="abortado",
            abort_origin="manual",
        )
        # 1 em pr_aberto
        _seed_ciclo(
            conn,
            cid="c5",
            project="mmb-cockpit",
            planner_invoked_at="2026-05-12T09:00:00Z",
            status="pr_aberto",
        )
        # Outro projeto (não deve aparecer)
        _seed_ciclo(
            conn,
            cid="other",
            project="mmb-aquarium",
            planner_invoked_at="2026-05-10T10:00:00Z",
            status="completo",
            closed_complete_at="2026-05-10T10:10:00Z",
            cost_usd=99.0,
        )

    r = client.get("/api/projetos/mmb-cockpit/metricas")
    assert r.status_code == 200
    body = r.json()
    assert body["projeto_id"] == "mmb-cockpit"
    assert body["ciclos_count"] == 5
    assert body["custo_total_usd"] == 4.0  # 1.0 + 2.5 + 0.5
    assert body["status_breakdown"] == {
        "completo": 2,
        "abortado": 2,
        "pr_aberto": 1,
    }
    assert body["abort_breakdown"] == {"heartbeat": 1, "manual": 1}
    assert body["tempo_medio_ciclo_segundos"] == 90.0


def test_projeto_metricas_filtra_por_days(client: TestClient, db_path: Path) -> None:
    now = datetime.now(UTC)
    recente = (now - timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    antigo = (now - timedelta(days=100)).strftime("%Y-%m-%dT%H:%M:%SZ")

    with get_conn(db_path) as conn:
        _seed_projeto(conn, "mmb-cockpit")
        _seed_epico(conn)
        _seed_ciclo(
            conn,
            cid="c_recente",
            project="mmb-cockpit",
            planner_invoked_at=recente,
            status="completo",
            cost_usd=1.0,
        )
        _seed_ciclo(
            conn,
            cid="c_antigo",
            project="mmb-cockpit",
            planner_invoked_at=antigo,
            status="completo",
            cost_usd=10.0,
        )

    # Sem `days`: pega ambos.
    body_all = client.get("/api/projetos/mmb-cockpit/metricas").json()
    assert body_all["ciclos_count"] == 2
    assert body_all["custo_total_usd"] == 11.0

    # Com days=30: só o recente.
    body_recent = client.get("/api/projetos/mmb-cockpit/metricas?days=30").json()
    assert body_recent["ciclos_count"] == 1
    assert body_recent["custo_total_usd"] == 1.0
    assert body_recent["status_breakdown"] == {"completo": 1}
