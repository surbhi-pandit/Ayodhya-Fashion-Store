from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from fastapi.middleware.cors import CORSMiddleware

import logging
import sqlite3
import uuid
from pathlib import Path
from typing import Optional

from rag_pipeline import ask_rag, vector_store

# Conversation database is stored beside this file.
DB_PATH = Path(__file__).with_name("chat_history.db")
MAX_HISTORY_MESSAGES = 10  # Last 5 user/assistant exchanges


def get_db():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database():
    with get_db() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_session "
            "ON messages(session_id, id)"
        )


initialize_database()

app = FastAPI(
    title="Ayodhya Fashion RAG Chatbot API",
    description="AI-powered customer support chatbot using RAG, ChromaDB and Gemini with conversational memory.",
    version="1.1.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Restrict to your store domain before production.
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"]
)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    session_id: Optional[str] = Field(default=None, min_length=1, max_length=100)


class ChatResponse(BaseModel):
    question: str
    answer: str
    status: str
    session_id: str


def get_recent_history(session_id: str):
    with get_db() as connection:
        rows = connection.execute(
            """
            SELECT role, content FROM (
                SELECT id, role, content
                FROM messages
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT ?
            )
            ORDER BY id ASC
            """,
            (session_id, MAX_HISTORY_MESSAGES)
        ).fetchall()
    return [{"role": row["role"], "content": row["content"]} for row in rows]


def save_message(session_id: str, role: str, content: str):
    with get_db() as connection:
        connection.execute(
            "INSERT INTO messages (session_id, role, content) VALUES (?, ?, ?)",
            (session_id, role, content)
        )


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "message": "Ayodhya Fashion RAG API is running.",
        "vector_database": "connected",
        "stored_chunks": vector_store._collection.count(),
        "conversation_memory": "sqlite"
    }


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest):
    question = request.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    # Create a new independent conversation if the client did not send an ID.
    session_id = request.session_id or str(uuid.uuid4())

    try:
        history = get_recent_history(session_id)
        print("\\nCustomer Question:", question)
        print("Conversation session:", session_id)

        answer = ask_rag(question, chat_history=history)
        if not answer:
            raise RuntimeError("Empty response from RAG pipeline.")

        # Save only after a successful answer, keeping user/assistant turns paired.
        save_message(session_id, "user", question)
        save_message(session_id, "assistant", answer)

        return ChatResponse(
            question=question,
            answer=answer,
            status="success",
            session_id=session_id
        )

    except Exception:
        logging.exception("RAG chatbot request failed")
        raise HTTPException(
            status_code=500,
            detail="Sorry, something went wrong. Please try again."
        )


@app.get("/history/{session_id}")
def get_chat_history(session_id: str):
    return {"session_id": session_id, "messages": get_recent_history(session_id)}


@app.delete("/history/{session_id}")
def clear_chat_history(session_id: str):
    with get_db() as connection:
        connection.execute(
            "DELETE FROM messages WHERE session_id = ?", (session_id,)
        )
    return {"status": "success", "message": "Conversation history cleared."}
