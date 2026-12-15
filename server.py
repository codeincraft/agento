"""
HTTP API for the Agentic Chatbot, used by the TypeScript frontend in ./frontend.

Run locally:
    uvicorn server:app --reload --port 8000

Endpoints
    GET    /api/threads                    list chats (newest first)
    PATCH  /api/threads/{id}               rename a chat
    DELETE /api/threads/{id}               delete a chat
    GET    /api/threads/{id}/messages      chat history + pending approval
    POST   /api/chat                       send a message (Server-Sent Events stream)
    POST   /api/threads/{id}/resume        approve / reject a pending action (SSE stream)
    POST   /api/upload                     upload a PDF for the RAG tool
    GET    /api/random-name                a random chat name suggestion

Stream events (each `data:` is JSON)
    thread     {id, title, created_at, updated_at}   thread the reply belongs to
    tool       {name, status: "running" | "done"}
    token      {text}
    interrupt  {prompt}                               human approval needed
    error      {message}
    done       {}
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Iterator

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langgraph.types import Command
from pydantic import BaseModel

import thread_store
from backend import chatbot, ingest_rag_document

app = FastAPI(title="Agentic Chatbot API")

thread_store.backfill_existing_threads()


# ----------------------------------------------------------------- helpers

def _config(thread_id: str, run_name: str) -> dict:
    return {
        "configurable": {"thread_id": thread_id},
        "metadata": {"thread_id": thread_id},
        "run_name": run_name,
    }


def _text(content) -> str:
    """Message content can be a string or a list of content blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in content
        )
    return ""


def get_pending_interrupt(thread_id: str):
    """First unresolved LangGraph interrupt for a thread, or None."""
    try:
        snapshot = chatbot.get_state({"configurable": {"thread_id": thread_id}})
    except Exception:
        return None

    interrupts = getattr(snapshot, "interrupts", ()) or ()
    if interrupts:
        return interrupts[0]

    for task in getattr(snapshot, "tasks", ()) or ():
        task_interrupts = getattr(task, "interrupts", ()) or ()
        if task_interrupts:
            return task_interrupts[0]
    return None


def _friendly_error(error: Exception) -> str:
    text = str(error)
    if "rate_limit_exceeded" in text or "Request too large" in text or "429" in text:
        return (
            "The AI provider's rate limit was reached (Groq free tier: 8,000 tokens per minute). "
            "Wait a minute and try again, or start a new chat for a fresh, shorter context."
        )
    return text


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _stream_graph(graph_input, thread_id: str, run_name: str) -> Iterator[str]:
    """Run the graph and translate its message stream into SSE events."""
    announced_tools: set[str] = set()

    try:
        for chunk, _metadata in chatbot.stream(
            graph_input,
            config=_config(thread_id, run_name),
            stream_mode="messages",
        ):
            if isinstance(chunk, ToolMessage):
                yield _sse("tool", {"name": chunk.name or "tool", "status": "done"})

            elif isinstance(chunk, (AIMessageChunk, AIMessage)):
                # Announce a tool as soon as the model starts calling it
                for call in getattr(chunk, "tool_call_chunks", None) or []:
                    name = call.get("name")
                    if name and name not in announced_tools:
                        announced_tools.add(name)
                        yield _sse("tool", {"name": name, "status": "running"})

                text = _text(chunk.content)
                if text:
                    yield _sse("token", {"text": text})

        pending = get_pending_interrupt(thread_id)
        if pending is not None:
            yield _sse("interrupt", {"prompt": str(pending.value)})

    except Exception as error:  # surface failures to the UI instead of a dead stream
        yield _sse("error", {"message": _friendly_error(error)})

    finally:
        thread_store.touch_thread(thread_id)
        yield _sse("done", {})


def _sse_response(events: Iterator[str]) -> StreamingResponse:
    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ----------------------------------------------------------------- threads

class RenameRequest(BaseModel):
    title: str


@app.get("/api/threads")
def list_threads():
    return thread_store.list_threads()


@app.get("/api/random-name")
def random_name():
    return {"title": thread_store.random_title()}


@app.patch("/api/threads/{thread_id}")
def rename_thread(thread_id: str, body: RenameRequest):
    if not thread_store.get_thread(thread_id):
        raise HTTPException(404, "Thread not found")
    return thread_store.rename_thread(thread_id, body.title)


@app.delete("/api/threads/{thread_id}", status_code=204)
def delete_thread(thread_id: str):
    thread_store.delete_thread(thread_id)


@app.get("/api/threads/{thread_id}/messages")
def get_messages(thread_id: str):
    thread = thread_store.get_thread(thread_id)
    if not thread:
        raise HTTPException(404, "Thread not found")

    state = chatbot.get_state({"configurable": {"thread_id": thread_id}})
    messages = []
    tools_since_last_reply: list[str] = []

    for message in state.values.get("messages", []):
        if isinstance(message, HumanMessage):
            messages.append({"role": "user", "content": _text(message.content)})
            tools_since_last_reply = []
        elif isinstance(message, ToolMessage):
            if message.name and message.name not in tools_since_last_reply:
                tools_since_last_reply.append(message.name)
        elif isinstance(message, AIMessage):
            content = _text(message.content)
            if content:
                messages.append(
                    {"role": "assistant", "content": content, "tools": tools_since_last_reply}
                )
                tools_since_last_reply = []

    pending = get_pending_interrupt(thread_id)
    return {
        "thread": thread,
        "messages": messages,
        "pending_interrupt": {"prompt": str(pending.value)} if pending else None,
    }


# ----------------------------------------------------------------- chat

class ChatRequest(BaseModel):
    message: str
    thread_id: str | None = None  # omit to start a new chat
    title: str | None = None      # optional name for a new chat


@app.post("/api/chat")
def chat(body: ChatRequest):
    message = body.message.strip()
    if not message:
        raise HTTPException(400, "Message is empty")

    if body.thread_id:
        thread = thread_store.get_thread(body.thread_id)
        if not thread:
            raise HTTPException(404, "Thread not found")
        if get_pending_interrupt(body.thread_id) is not None:
            raise HTTPException(409, "This chat is waiting for your approval first")
    else:
        thread = thread_store.create_thread(title=body.title, first_message=message)

    def events():
        yield _sse("thread", thread)
        yield from _stream_graph(
            {"messages": [HumanMessage(content=message)]}, thread["id"], "chat_trace"
        )

    return _sse_response(events())


class ResumeRequest(BaseModel):
    decision: str  # "yes" approves, anything else rejects


@app.post("/api/threads/{thread_id}/resume")
def resume(thread_id: str, body: ResumeRequest):
    if get_pending_interrupt(thread_id) is None:
        raise HTTPException(409, "There is no pending action to approve or reject")

    return _sse_response(
        _stream_graph(Command(resume=body.decision), thread_id, "hitl_resume_trace")
    )


# ----------------------------------------------------------------- uploads

@app.post("/api/upload")
async def upload_pdf(file: UploadFile = File(...)):
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are supported")

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as temporary_file:
            temporary_file.write(await file.read())
            temporary_path = temporary_file.name
        ingest_rag_document(temporary_path, filename=file.filename)
    except Exception as error:
        raise HTTPException(500, f"PDF processing failed: {error}")
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.remove(temporary_path)

    return {"filename": file.filename, "status": "indexed"}


# ----------------------------------------------------------------- frontend

FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"

if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        file = (FRONTEND_DIST / full_path).resolve()
        if full_path and file.is_relative_to(FRONTEND_DIST.resolve()) and file.is_file():
            return FileResponse(file)
        return FileResponse(FRONTEND_DIST / "index.html")
