"""Envoltorio FastAPI opcional del motor (start.bat / uso aparte).

El servidor de SMART Validation NO usa esto: importa `app.motor` y lo llama directo. Este archivo solo
expone el mismo nucleo por HTTP (misma forma de pedido y respuesta) y es el unico que necesita FastAPI.
"""
from typing import Any, Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import motor

app = FastAPI(title="SMART Validation Analytics", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    # Acepta cualquier origen local (localhost, 127.0.0.1, IPs privadas LAN)
    # en cualquier puerto. En producción, configurar SMART_ANALYTICS_CORS_ORIGIN.
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1|(10|192\.168)\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[01])\.\d{1,3}):\d+",
    allow_credentials=True,
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)


class AnalyzeRequest(BaseModel):
    projectId: str
    documents: dict[str, Any]
    executionExcelB64: Optional[str] = None


class CoherencePackRequest(BaseModel):
    projectId: str
    documents: dict[str, Any]
    generatingFor: str = ''


def _responder(metodo: str, ruta: str, cuerpo: Any) -> JSONResponse:
    estado, datos = motor.responder(metodo, ruta, cuerpo)
    return JSONResponse(status_code=estado, content=datos)


@app.get("/health")
def health():
    return _responder("GET", "/health", None)


@app.post("/coherence-pack")
def coherence_pack(req: CoherencePackRequest):
    """Context Pack de coherencia ANTES de crear un documento (ids, próximos ids, saltos, referencias válidas)."""
    return _responder("POST", "/coherence-pack", req.model_dump())


@app.post("/analyze")
def analyze_cycle(req: AnalyzeRequest):
    return _responder("POST", "/analyze", req.model_dump())
