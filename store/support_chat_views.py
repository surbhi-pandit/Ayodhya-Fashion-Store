"""Django API endpoints for the AI Customer Support Chatbot.

Runs in **embedded mode** by default (`CHATBOT_MODE=embedded`), executing the
RAG pipeline (Gemini + ChromaDB + Hugging Face embeddings + SQLite memory)
directly inside Django so only `python manage.py runserver` (or WSGI) is needed.

An optional remote FastAPI proxy mode (`CHATBOT_MODE=remote`) is preserved for
deployments that prefer hosting the chatbot as a separate microservice.

Security:
- `GEMINI_API_KEY` never leaves the backend.
- Every conversation is bound to a server-controlled `session_id` inside
  Django's signed session (`u<user_id>_<uuid>` or `g_<uuid>`). Spoofed IDs sent
  by clients are ignored.
- Protected by Django CSRF and `SimpleRateLimitMiddleware`.
"""

import json
import logging
import re
import uuid

import requests
from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import support_chat_rag

logger = logging.getLogger(__name__)

SESSION_KEY = 'support_chat_session_id'
MAX_QUESTION_LENGTH = 2000
_SAFE_SESSION_RE = re.compile(r'^[A-Za-z0-9_-]{8,100}$')


def _is_embedded_mode() -> bool:
    return getattr(settings, 'CHATBOT_MODE', 'embedded').strip().lower() != 'remote'


def _chatbot_base_url() -> str:
    return getattr(settings, 'CHATBOT_API_URL', 'http://127.0.0.1:8001').rstrip('/')


def _chatbot_headers() -> dict[str, str]:
    headers = {'Accept': 'application/json', 'Content-Type': 'application/json'}
    api_key = getattr(settings, 'CHATBOT_INTERNAL_API_KEY', '').strip()
    if api_key:
        headers['X-Internal-API-Key'] = api_key
    return headers


def _chatbot_timeout() -> tuple[float, float]:
    connect_t = float(getattr(settings, 'CHATBOT_CONNECT_TIMEOUT', 5))
    read_t = float(getattr(settings, 'CHATBOT_REQUEST_TIMEOUT', 45))
    return (connect_t, read_t)


def _get_or_create_chat_session_id(request, *, create: bool = True) -> str | None:
    """Return a server-owned, user-scoped conversation ID stored in Django's session."""
    if not request.session.session_key and not create:
        return None

    existing = request.session.get(SESSION_KEY)
    user_prefix = f"u{request.user.id}_" if request.user.is_authenticated else 'g_'

    if existing and isinstance(existing, str) and _SAFE_SESSION_RE.match(existing):
        if request.user.is_authenticated and not existing.startswith(user_prefix):
            existing = None
        elif not request.user.is_authenticated and not existing.startswith('g_'):
            existing = None
        else:
            return existing

    if not create:
        return None

    new_id = f"{user_prefix}{uuid.uuid4().hex}"
    request.session[SESSION_KEY] = new_id
    request.session.modified = True
    return new_id


def _rotate_chat_session_id(request) -> str:
    user_prefix = f"u{request.user.id}_" if request.user.is_authenticated else 'g_'
    new_id = f"{user_prefix}{uuid.uuid4().hex}"
    request.session[SESSION_KEY] = new_id
    request.session.modified = True
    return new_id


def _friendly_upstream_error(exc: Exception) -> tuple[str, int]:
    if isinstance(exc, requests.Timeout):
        return (
            'The support assistant is taking longer than usual to respond. Please try again in a moment.',
            504,
        )
    if isinstance(exc, requests.ConnectionError):
        return (
            'Our AI support assistant is currently unavailable. Please try again shortly or reach out to store support.',
            503,
        )
    return (
        'Sorry, the support assistant ran into a temporary issue. Please try again shortly.',
        502,
    )


@require_GET
def support_chat_health(request):
    """Report chatbot readiness (embedded RAG or optional remote FastAPI service)."""
    if _is_embedded_mode():
        info = support_chat_rag.check_health()
        is_ok = info.get('status') in ('healthy', 'ready')
        return JsonResponse({'ok': is_ok, **info}, status=200 if is_ok else 503)

    try:
        resp = requests.get(
            f"{_chatbot_base_url()}/health",
            headers=_chatbot_headers(),
            timeout=(3, 6),
        )
        if resp.ok:
            return JsonResponse({'ok': True, 'status': 'online', 'mode': 'remote'})
        return JsonResponse({'ok': False, 'status': 'degraded', 'mode': 'remote'}, status=503)
    except requests.RequestException:
        return JsonResponse({'ok': False, 'status': 'offline', 'mode': 'remote'}, status=503)


@require_POST
def support_chat_send(request):
    """Validate and answer a customer support question."""
    try:
        payload = json.loads(request.body.decode('utf-8')) if request.body else {}
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Invalid JSON request body.'}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({'ok': False, 'error': 'Invalid request payload.'}, status=400)

    question = str(payload.get('question', '')).strip()
    if not question:
        return JsonResponse({'ok': False, 'error': 'Please enter a message before sending.'}, status=400)
    if len(question) > MAX_QUESTION_LENGTH:
        return JsonResponse(
            {'ok': False, 'error': f'Message must be {MAX_QUESTION_LENGTH} characters or fewer.'},
            status=400,
        )

    session_id = _get_or_create_chat_session_id(request, create=True)

    if _is_embedded_mode():
        try:
            answer = support_chat_rag.answer_for_session(session_id, question)
        except support_chat_rag.ChatbotUnavailableError as exc:
            logger.warning('Embedded support chatbot unavailable: %s', exc)
            return JsonResponse(
                {
                    'ok': False,
                    'error': 'Our AI support assistant is currently unavailable. Please try again shortly or reach out to store support.',
                },
                status=503,
            )
        except Exception:
            logger.exception('Embedded support chatbot failed')
            return JsonResponse(
                {'ok': False, 'error': 'Sorry, I am having trouble answering right now. Please try again in a moment.'},
                status=502,
            )

        return JsonResponse({
            'ok': True,
            'question': question,
            'answer': answer,
            'status': 'success',
        })

    # Optional remote FastAPI proxy mode
    try:
        resp = requests.post(
            f"{_chatbot_base_url()}/chat",
            json={'question': question, 'session_id': session_id},
            headers=_chatbot_headers(),
            timeout=_chatbot_timeout(),
        )
    except requests.RequestException as exc:
        logger.warning('Support chatbot upstream error: %s', exc)
        msg, code = _friendly_upstream_error(exc)
        return JsonResponse({'ok': False, 'error': msg}, status=code)

    try:
        data = resp.json()
    except ValueError:
        logger.warning('Support chatbot returned non-JSON response (status=%s)', resp.status_code)
        return JsonResponse(
            {'ok': False, 'error': 'Received an unexpected response from the support assistant.'},
            status=502,
        )

    if not resp.ok:
        detail = data.get('detail') if isinstance(data, dict) else None
        status_code = resp.status_code if 400 <= resp.status_code < 600 else 502
        if status_code >= 500:
            detail = 'Sorry, I am having trouble answering right now. Please try again in a moment.'
        return JsonResponse(
            {'ok': False, 'error': detail or 'Unable to process your question right now.'},
            status=status_code,
        )

    answer = (data.get('answer') or '').strip() if isinstance(data, dict) else ''
    if not answer:
        return JsonResponse(
            {'ok': False, 'error': 'Sorry, I could not generate a response. Please try again.'},
            status=502,
        )

    return JsonResponse({
        'ok': True,
        'question': question,
        'answer': answer,
        'status': 'success',
    })


@require_http_methods(['GET', 'DELETE'])
def support_chat_history(request):
    """Fetch or clear ONLY the current customer's server-scoped conversation history."""
    if request.method == 'GET':
        session_id = _get_or_create_chat_session_id(request, create=False)
        if not session_id:
            return JsonResponse({'ok': True, 'messages': []})

        if _is_embedded_mode():
            try:
                raw_msgs = support_chat_rag.get_recent_history(session_id)
                safe_msgs = [
                    {'role': 'user' if m.get('role') == 'user' else 'assistant', 'content': str(m.get('content', ''))}
                    for m in raw_msgs
                    if isinstance(m, dict) and m.get('content')
                ]
                return JsonResponse({'ok': True, 'messages': safe_msgs})
            except Exception:
                logger.exception('Embedded support chatbot history fetch failed')
                return JsonResponse({'ok': False, 'messages': [], 'error': 'Unable to load history.'}, status=503)

        try:
            resp = requests.get(
                f"{_chatbot_base_url()}/history/{session_id}",
                headers=_chatbot_headers(),
                timeout=(3, 10),
            )
            if not resp.ok:
                return JsonResponse({'ok': False, 'messages': [], 'error': 'Unable to load history.'}, status=503)
            data = resp.json()
            raw_msgs = data.get('messages', []) if isinstance(data, dict) else []
            safe_msgs = [
                {'role': 'user' if m.get('role') == 'user' else 'assistant', 'content': str(m.get('content', ''))}
                for m in raw_msgs
                if isinstance(m, dict) and m.get('content')
            ]
            return JsonResponse({'ok': True, 'messages': safe_msgs})
        except (requests.RequestException, ValueError) as exc:
            logger.warning('Support chatbot history fetch failed: %s', exc)
            return JsonResponse({'ok': False, 'messages': [], 'error': 'Assistant offline.'}, status=503)

    # DELETE: clear history for current session and rotate to a fresh session ID
    session_id = _get_or_create_chat_session_id(request, create=False)
    cleared_ok = True
    if session_id:
        if _is_embedded_mode():
            try:
                support_chat_rag.clear_history(session_id)
            except Exception:
                logger.exception('Embedded support chatbot history delete failed')
                cleared_ok = False
        else:
            try:
                resp = requests.delete(
                    f"{_chatbot_base_url()}/history/{session_id}",
                    headers=_chatbot_headers(),
                    timeout=(3, 10),
                )
                cleared_ok = resp.ok
            except requests.RequestException as exc:
                logger.warning('Support chatbot history delete failed: %s', exc)
                cleared_ok = False

    _rotate_chat_session_id(request)
    return JsonResponse({
        'ok': True,
        'cleared_remote': cleared_ok,
        'message': 'Conversation history cleared.',
    })
