import asyncio
import json
import logging
import time
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from claude_agent_sdk import (
    AssistantMessage,
    ResultMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
)

from app.core.dependencies import (
    get_session_id,
    get_session_manager,
    get_store,
    require_api_key,
)
from app.schemas.session import InterruptResponse
from app.services.chat_service import extract_last_user_message, openai_done, openai_sse, sse_event

router = APIRouter()
logger = logging.getLogger(__name__)


def _format_result_content(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, indent=2)
    except Exception:
        return str(value)


@router.post("/v1/chat/completions")
async def chat_completions(request: Request):
    api_key = await require_api_key(request)
    session_id = get_session_id(request)
    store = get_store()
    session = await store.get_session(session_id)
    if not session or session["api_key_id"] != api_key["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    payload = await request.json()
    messages = payload.get("messages") or []
    if not isinstance(messages, list):
        raise HTTPException(status_code=400, detail="messages must be a list")
    prompt = extract_last_user_message(messages)
    if not prompt:
        raise HTTPException(status_code=400, detail="No user message found")

    model = payload.get("model") or "claude"
    completion_id = f"chatcmpl-{uuid.uuid4().hex}"
    created = int(time.time())
    prompt_len = len(prompt)
    logger.info(
        "Chat request start session=%s api_key_id=%s messages=%d prompt_len=%d",
        session_id,
        api_key["id"],
        len(messages),
        prompt_len,
    )

    session_manager = get_session_manager()

    async def generate():
        response_queue = None
        assistant_thought = []
        role_sent = False
        tool_use_ids: set[str] = set()
        tool_result_ids: set[str] = set()
        status_end_sent = False
        had_error = False
        result_seen = False
        try:
            await store.add_message(session_id, "user", prompt, kind="message")
            await store.set_title_if_empty(session_id, prompt[:80])
            response_queue = await session_manager.enqueue_query(prompt, session_id)
            status_payload = {"state": "thinking_start"}
            await store.add_message(
                session_id, "assistant", "", kind="status", metadata=status_payload
            )
            yield sse_event("status", status_payload)

            while True:
                kind, payload_msg = await response_queue.get()
                print(payload_msg)
                if kind == "done":
                    break
                if kind == "error":
                    error_payload = {"state": "error", "message": str(payload_msg)}
                    await store.add_message(
                        session_id,
                        "assistant",
                        "",
                        kind="status",
                        metadata=error_payload,
                    )
                    yield sse_event("status", error_payload)
                    status_end_sent = True
                    had_error = True
                    yield openai_sse(
                        {
                            "error": {
                                "message": str(payload_msg),
                                "type": "server_error",
                            }
                        }
                    )
                    break

                msg = payload_msg
                if hasattr(msg, "subtype") and msg.subtype == "init":
                    session_token = None
                    if hasattr(msg, "session_id"):
                        session_token = msg.session_id
                    elif hasattr(msg, "data") and isinstance(msg.data, dict):
                        session_token = msg.data.get("session_id")
                    if session_token:
                        await store.update_session_claude_id(session_id, session_token)
                        await session_manager.update_claude_session_id(
                            session_id, session_token
                        )
                    continue

                if isinstance(msg, AssistantMessage):
                    for block in msg.content:
                        if isinstance(block, ToolUseBlock):
                            tool_id = getattr(block, "id", "")
                            if tool_id and tool_id in tool_use_ids:
                                continue
                            if tool_id:
                                tool_use_ids.add(tool_id)
                            tool_payload = {
                                "tool": block.name,
                                "input": block.input,
                                "tool_use_id": tool_id,
                            }
                            await store.add_message(
                                session_id,
                                "assistant",
                                "",
                                kind="tool_use",
                                metadata=tool_payload,
                            )
                            yield sse_event("tool_use", tool_payload)
                            continue
                        if isinstance(block, ToolResultBlock):
                            result_id = getattr(block, "tool_use_id", "")
                            if result_id and result_id in tool_result_ids:
                                continue
                            if result_id:
                                tool_result_ids.add(result_id)
                            result_value = (
                                getattr(block, "output", None)
                                or getattr(block, "result", None)
                                or getattr(block, "content", None)
                            )
                            result_payload = {
                                "tool_use_id": result_id,
                                "output": result_value,
                            }
                            await store.add_message(
                                session_id,
                                "assistant",
                                "",
                                kind="tool_result",
                                metadata=result_payload,
                            )
                            yield sse_event("tool_result", result_payload)
                            continue
                        if isinstance(block, TextBlock) and isinstance(block.text, str):
                            if not role_sent:
                                yield openai_sse(
                                    {
                                        "id": completion_id,
                                        "object": "chat.completion.chunk",
                                        "created": created,
                                        "model": model,
                                        "choices": [
                                            {
                                                "index": 0,
                                                "delta": {"role": "assistant"},
                                                "finish_reason": None,
                                            }
                                        ],
                                    }
                                )
                                role_sent = True
                            assistant_thought.append(block.text)
                            yield openai_sse(
                                {
                                    "id": completion_id,
                                    "object": "chat.completion.chunk",
                                    "created": created,
                                    "model": model,
                                    "choices": [
                                        {
                                            "index": 0,
                                            "delta": {"content": block.text},
                                            "finish_reason": None,
                                        }
                                    ],
                                }
                            )
                    continue

                if isinstance(msg, ResultMessage):
                    if result_seen:
                        continue
                    result_seen = True
                    result_text = _format_result_content(getattr(msg, "result", None))
                    logger.info("Chat stream result_text=%s", result_text)
                    result_payload = {"content": result_text}
                    await store.add_message(
                        session_id,
                        "assistant",
                        result_text,
                        kind="result",
                    )
                    yield sse_event("result", result_payload)
                    continue

            if assistant_thought:
                await store.add_message(
                    session_id,
                    "assistant",
                    "".join(assistant_thought),
                    kind="thinking",
                )
            await store.touch_session(session_id)
            if had_error:
                logger.error(
                    "Chat stream error session=%s completion=%s",
                    session_id,
                    completion_id,
                )
                return
            status_payload = {"state": "thinking_end"}
            await store.add_message(
                session_id, "assistant", "", kind="status", metadata=status_payload
            )
            yield sse_event("status", status_payload)
            status_end_sent = True
            logger.info(
                "Chat stream complete session=%s completion=%s",
                session_id,
                completion_id,
            )
            yield openai_sse(
                {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "delta": {},
                            "finish_reason": "stop",
                        }
                    ],
                }
            )
            yield openai_done()
        except asyncio.CancelledError:
            logger.warning(
                "Chat stream cancelled session=%s completion=%s",
                session_id,
                completion_id,
            )
            if assistant_thought:
                await asyncio.shield(
                    store.add_message(
                        session_id,
                        "assistant",
                        "".join(assistant_thought),
                        kind="thinking",
                    )
                )
            if not status_end_sent:
                await asyncio.shield(
                    store.add_message(
                        session_id,
                        "assistant",
                        "",
                        kind="status",
                        metadata={"state": "cancelled"},
                    )
                )
            if response_queue:
                await session_manager.interrupt(session_id=session_id)
            raise
        except Exception as e:
            logger.error(
                "Chat stream failed session=%s completion=%s error=%s",
                session_id,
                completion_id,
                e,
                exc_info=True,
            )
            raise

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/interrupt", response_model=InterruptResponse)
async def interrupt(request: Request):
    api_key = await require_api_key(request)
    session_id = get_session_id(request)
    store = get_store()
    session = await store.get_session(session_id)
    if not session or session["api_key_id"] != api_key["id"]:
        raise HTTPException(status_code=404, detail="Session not found")
    session_manager = get_session_manager()
    await session_manager.interrupt(session_id=session_id)
    logger.info("Interrupt requested session=%s api_key_id=%s", session_id, api_key["id"])
    return {"success": True, "message": "Task interrupted"}
