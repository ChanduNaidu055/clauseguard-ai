import json
import os
import tempfile
from contextlib import asynccontextmanager
from typing import List

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.database import AuditRecord, get_db, init_db
from backend.rag_engine import ClauseGuardRAG, RedFlag


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="ClauseGuard AI",
    description="RAG-based policy and contract red-flag auditor",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

rag = ClauseGuardRAG()


class QuestionRequest(BaseModel):
    doc_id: str = Field(..., min_length=3)
    question: str = Field(..., min_length=2, max_length=500)


class QuestionResponse(BaseModel):
    doc_id: str
    question: str
    answer: str
    pages_referenced: List[int]


class AuditResponse(BaseModel):
    doc_id: str
    filename: str
    document_type: str
    overall_risk: str
    summary: str
    red_flags: List[RedFlag]
    total_chunks: int


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post("/audit", response_model=AuditResponse)
async def audit_pdf(file: UploadFile = File(...), db: Session = Depends(get_db)):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    tmp_path = None
    try:
        contents = await file.read()
        if not contents:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
            tmp.write(contents)
            tmp_path = tmp.name

        doc_id, vectorstore, total_chunks = rag.ingest_pdf(tmp_path)
        report = rag.audit_document(vectorstore)

        record = AuditRecord(
            doc_id=doc_id,
            filename=file.filename,
            document_type=report.document_type,
            overall_risk=report.overall_risk,
            summary=report.summary,
            red_flags_json=json.dumps([flag.model_dump() for flag in report.red_flags]),
            total_chunks=total_chunks,
        )
        db.add(record)
        db.commit()

        return AuditResponse(
            doc_id=doc_id,
            filename=file.filename,
            document_type=report.document_type,
            overall_risk=report.overall_risk,
            summary=report.summary,
            red_flags=report.red_flags,
            total_chunks=total_chunks,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Audit failed: {exc}") from exc
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)


@app.post("/ask", response_model=QuestionResponse)
def ask_document(payload: QuestionRequest, db: Session = Depends(get_db)):
    record = db.query(AuditRecord).filter(AuditRecord.doc_id == payload.doc_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Document ID not found.")

    try:
        answer, pages = rag.ask_question(payload.doc_id, payload.question)
        return QuestionResponse(
            doc_id=payload.doc_id,
            question=payload.question,
            answer=answer,
            pages_referenced=pages,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to answer question: {exc}") from exc


@app.get("/history")
def list_audits(limit: int = 20, db: Session = Depends(get_db)):
    records = (
        db.query(AuditRecord)
        .order_by(AuditRecord.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "doc_id": r.doc_id,
            "filename": r.filename,
            "document_type": r.document_type,
            "overall_risk": r.overall_risk,
            "red_flag_count": len(json.loads(r.red_flags_json)),
            "created_at": r.created_at.isoformat(),
        }
        for r in records
    ]


@app.get("/history/{doc_id}", response_model=AuditResponse)
def get_audit_detail(doc_id: str, db: Session = Depends(get_db)):
    record = db.query(AuditRecord).filter(AuditRecord.doc_id == doc_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Audit record not found.")

    return AuditResponse(
        doc_id=record.doc_id,
        filename=record.filename,
        document_type=record.document_type,
        overall_risk=record.overall_risk,
        summary=record.summary,
        red_flags=json.loads(record.red_flags_json),
        total_chunks=record.total_chunks,
    )

@app.delete("/history")
def clear_history(db: Session = Depends(get_db)):
    records = db.query(AuditRecord).all()
    for record in records:
        rag.delete_collection(record.doc_id)

    deleted_count = db.query(AuditRecord).delete()
    db.commit()
    return {"deleted": deleted_count}


@app.delete("/history/{doc_id}")
def delete_audit(doc_id: str, db: Session = Depends(get_db)):
    record = db.query(AuditRecord).filter(AuditRecord.doc_id == doc_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Audit record not found.")

    rag.delete_collection(doc_id)
    db.delete(record)
    db.commit()
    return {"deleted": doc_id}