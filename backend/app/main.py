from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.answers import answer_stream
from app.config import settings
from app.db import get_db, session_factory
from app.models import Build, Conversation, Message


@asynccontextmanager
async def lifespan(app):
    async with session_factory()() as db:
        await db.execute(
            update(Message)
            .where(Message.status.in_(["retrieving", "generating"]))
            .values(status="interrupted")
        )
        await db.commit()
    yield


app = FastAPI(title="Vulkan RAG", lifespan=lifespan)
DB = Annotated[AsyncSession, Depends(get_db)]


@app.middleware("http")
async def local_request_guard(request: Request, call_next):
    if request.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse({"detail": "不接受跨站请求。"}, status_code=403)
    try:
        length = int(request.headers.get("content-length", "0"))
    except ValueError:
        return JSONResponse({"detail": "请求长度无效。"}, status_code=400)
    if length > 256000 or length < 0:
        return JSONResponse({"detail": "请求过大。"}, status_code=413)
    return await call_next(request)


class ConversationInput(BaseModel):
    title: str = Field(default="新会话", min_length=1, max_length=100)
    target_version: Literal["", "1.0", "1.1", "1.2", "1.3", "1.4"] = ""
    extensions: list[str] = Field(default_factory=list, max_length=200)

    @field_validator("extensions")
    @classmethod
    def valid_extensions(cls, values):
        import re

        if any(not re.fullmatch(r"VK_[A-Za-z0-9_]{1,150}", v) for v in values):
            raise ValueError("扩展名必须采用 VK_... 格式")
        return sorted(set(values))


class Question(BaseModel):
    content: str = Field(min_length=1, max_length=50000)

    @field_validator("content")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("请输入问题")
        return value.strip()


def conversation_data(c: Conversation):
    return {
        "id": c.id,
        "title": c.title,
        "target_version": c.target_version,
        "extensions": c.extensions,
        "updated_at": c.updated_at,
    }


def message_data(m: Message):
    return {
        "id": m.id,
        "parent_id": m.parent_id,
        "role": m.role,
        "content": m.content,
        "status": m.status,
        "evidence": m.evidence,
        "details": m.details,
        "created_at": m.created_at,
    }


async def require_conversation(db: AsyncSession, id: UUID):
    conversation = await db.get(Conversation, str(id))
    if not conversation:
        raise HTTPException(404, "会话不存在")
    return conversation


@app.get("/api/health")
async def health(db: DB):
    try:
        await db.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception:
        return JSONResponse({"status": "database_unavailable"}, status_code=503)


@app.get("/api/status")
async def status(db: DB):
    config = settings()
    build = await db.scalar(select(Build).where(Build.active.is_(True)))
    return {
        "generation": {
            "configured": config.configured("generation"),
            "model": config.generation_model,
        },
        "embedding": {
            "configured": config.configured("embedding"),
            "model": config.embedding_model,
        },
        "knowledge": {
            "ready": bool(build),
            "build_id": build.id if build else None,
            "manifest": build.manifest if build else None,
            "chunk_count": build.chunk_count if build else 0,
        },
    }


@app.get("/api/conversations")
async def conversations(db: DB):
    rows = await db.scalars(
        select(Conversation).order_by(Conversation.updated_at.desc()).limit(200)
    )
    return [conversation_data(c) for c in rows]


@app.post("/api/conversations", status_code=201)
async def create_conversation(body: ConversationInput, db: DB):
    row = Conversation(**body.model_dump())
    db.add(row)
    await db.commit()
    return conversation_data(row)


@app.patch("/api/conversations/{id}")
async def edit_conversation(id: UUID, body: ConversationInput, db: DB):
    row = await require_conversation(db, id)
    active = await db.scalar(
        select(func.count())
        .select_from(Message)
        .where(Message.conversation_id == str(id), Message.status.in_(["retrieving", "generating"]))
    )
    if active:
        raise HTTPException(409, "请先停止当前回答，再调整会话设置")
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    row.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return conversation_data(row)


@app.delete("/api/conversations/{id}", status_code=204)
async def remove_conversation(id: UUID, db: DB):
    await require_conversation(db, id)
    await db.execute(delete(Conversation).where(Conversation.id == str(id)))
    await db.commit()


@app.get("/api/conversations/{id}/messages")
async def messages(id: UUID, db: DB):
    await require_conversation(db, id)
    rows = await db.scalars(
        select(Message)
        .where(Message.conversation_id == str(id))
        .order_by(Message.created_at, Message.id)
    )
    return [message_data(m) for m in rows]


async def start_answer(db: AsyncSession, conversation: Conversation, user: Message):
    assistant = Message(
        conversation_id=conversation.id, parent_id=user.id, role="assistant", status="retrieving"
    )
    db.add(assistant)
    conversation.updated_at = datetime.now(timezone.utc)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "会话中已有正在生成的回答，请先停止或等待完成") from None
    return StreamingResponse(
        answer_stream(conversation.id, assistant.id, user.id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/conversations/{id}/messages")
async def ask(id: UUID, body: Question, db: DB):
    conversation = await require_conversation(db, id)
    user = Message(conversation_id=str(id), role="user", content=body.content)
    db.add(user)
    await db.flush()
    if conversation.title == "新会话":
        conversation.title = body.content[:45]
    return await start_answer(db, conversation, user)


@app.post("/api/conversations/{id}/regenerate/{user_id}")
async def regenerate(id: UUID, user_id: UUID, db: DB):
    conversation = await require_conversation(db, id)
    user = await db.get(Message, str(user_id))
    if not user or user.conversation_id != str(id) or user.role != "user":
        raise HTTPException(404, "原问题不存在")
    return await start_answer(db, conversation, user)


@app.post("/api/messages/{id}/cancel")
async def cancel(id: UUID, db: DB):
    row = await db.get(Message, str(id))
    if not row:
        raise HTTPException(404, "回答不存在")
    row.cancel_requested = True
    await db.commit()
    return {"status": "cancellation_requested"}
