"""Rotas /api/projetos."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from mmb_logger.db import get_conn, list_projetos, metrics_projeto, projeto_exists
from mmb_logger.models import ProjetoMetricas, ProjetosListResponse

router = APIRouter(prefix="/api/projetos", tags=["projetos"])


@router.get("", response_model=ProjetosListResponse)
def list_projetos_route(request: Request) -> ProjetosListResponse:
    db_path = request.app.state.db_path
    with get_conn(db_path) as conn:
        items = list_projetos(conn)
    return ProjetosListResponse(items=items)


@router.get("/{projeto_id}/metricas", response_model=ProjetoMetricas)
def projeto_metricas_route(
    projeto_id: str,
    request: Request,
    days: int | None = Query(default=None, ge=1, le=365),
) -> ProjetoMetricas:
    db_path = request.app.state.db_path
    with get_conn(db_path) as conn:
        if not projeto_exists(conn, projeto_id):
            raise HTTPException(status_code=404, detail="Projeto não encontrado")
        data = metrics_projeto(conn, projeto_id, days=days)
    return ProjetoMetricas(**data)
