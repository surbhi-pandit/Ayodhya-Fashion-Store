(function () {
  'use strict';

  const API_BASE = '/api/support-chat/';
  const HISTORY_URL = '/api/support-chat/history/';
  const WELCOME_TEXT = 'Hello! Welcome to Ayodhya Fashion Store. How can I help you today?';
  const QUICK_QUESTIONS = [
    'What is your return policy?',
    'How can I track my order?',
    'What are the shipping charges?',
    'How can I request an exchange?',
    'What payment methods are available?',
  ];

  const toggleBtn = document.getElementById('support-chat-toggle');
  const chatWindow = document.getElementById('support-chat-window');
  const closeBtn = document.getElementById('support-chat-close');
  const clearBtn = document.getElementById('support-chat-clear');
  const chatForm = document.getElementById('support-chat-form');
  const inputEl = document.getElementById('support-chat-input');
  const sendBtn = document.getElementById('support-chat-send');
  const messagesEl = document.getElementById('support-chat-messages');
  const statusDot = document.querySelector('.support-chat-status-dot');
  const statusText = document.getElementById('support-chat-status-text');

  if (!toggleBtn || !chatWindow || !chatForm || !inputEl || !sendBtn || !messagesEl) {
    return;
  }

  let historyLoaded = false;
  let closeTimer = null;
  let isBusy = false;

  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.content) return meta.content;
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : '';
  }

  function formatTime(dateObj) {
    return (dateObj || new Date()).toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
    });
  }

  function setStatus(online, label) {
    if (statusDot) statusDot.classList.toggle('is-offline', !online);
    if (statusText) statusText.textContent = label || (online ? 'AI Customer Support' : 'Temporarily offline');
  }

  function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function appendMessage(text, sender, options = {}) {
    const row = document.createElement('div');
    row.className = `support-chat-row is-${sender}`;

    if (sender === 'bot') {
      const avatar = document.createElement('div');
      avatar.className = 'support-chat-msg-avatar';
      avatar.setAttribute('aria-hidden', 'true');
      avatar.textContent = 'AF';
      row.appendChild(avatar);
    }

    const content = document.createElement('div');
    content.className = 'support-chat-msg-content';

    const bubble = document.createElement('div');
    bubble.className = `support-chat-bubble is-${sender}${options.isError ? ' is-error' : ''}`;
    bubble.textContent = text;

    const time = document.createElement('span');
    time.className = 'support-chat-time';
    time.textContent = options.timeLabel || formatTime();

    content.appendChild(bubble);
    content.appendChild(time);
    row.appendChild(content);
    messagesEl.appendChild(row);
    scrollToBottom();
  }

  function renderWelcomeState() {
    messagesEl.innerHTML = '';

    const divider = document.createElement('div');
    divider.className = 'support-chat-divider';
    const span = document.createElement('span');
    span.textContent = 'Customer Support';
    divider.appendChild(span);
    messagesEl.appendChild(divider);

    appendMessage(WELCOME_TEXT, 'bot', { timeLabel: 'Just now' });

    const quickWrap = document.createElement('div');
    quickWrap.className = 'support-chat-quick';
    const heading = document.createElement('p');
    heading.textContent = 'Quick questions:';
    quickWrap.appendChild(heading);

    QUICK_QUESTIONS.forEach((q) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'support-chat-quick-btn';
      btn.dataset.question = q;
      btn.textContent = q;
      btn.addEventListener('click', () => sendMessage(q));
      quickWrap.appendChild(btn);
    });

    messagesEl.appendChild(quickWrap);
    scrollToBottom();
  }

  function showTyping() {
    hideTyping();
    const row = document.createElement('div');
    row.id = 'support-chat-typing';
    row.className = 'support-chat-row is-bot';

    const avatar = document.createElement('div');
    avatar.className = 'support-chat-msg-avatar';
    avatar.setAttribute('aria-hidden', 'true');
    avatar.textContent = 'AF';

    const dots = document.createElement('div');
    dots.className = 'support-chat-typing';
    dots.setAttribute('aria-label', 'Assistant is typing');
    for (let i = 0; i < 3; i += 1) {
      dots.appendChild(document.createElement('span'));
    }

    row.appendChild(avatar);
    row.appendChild(dots);
    messagesEl.appendChild(row);
    scrollToBottom();
  }

  function hideTyping() {
    const el = document.getElementById('support-chat-typing');
    if (el) el.remove();
  }

  function openChat() {
    clearTimeout(closeTimer);
    // Close AI Finder popup if open so floating panels never overlap
    const aiWidget = document.getElementById('ai-float-widget');
    if (aiWidget) aiWidget.classList.remove('is-open');

    chatWindow.removeAttribute('hidden');
    chatWindow.setAttribute('aria-hidden', 'false');
    toggleBtn.setAttribute('aria-expanded', 'true');
    void chatWindow.offsetWidth;
    chatWindow.classList.add('is-open');
    inputEl.focus({ preventScroll: true });

    if (!historyLoaded) {
      historyLoaded = true;
      restoreHistory();
    }
  }

  function closeChat() {
    chatWindow.classList.remove('is-open');
    chatWindow.setAttribute('aria-hidden', 'true');
    toggleBtn.setAttribute('aria-expanded', 'false');
    clearTimeout(closeTimer);
    closeTimer = setTimeout(() => {
      if (!chatWindow.classList.contains('is-open')) {
        chatWindow.setAttribute('hidden', '');
      }
    }, 230);
  }

  async function restoreHistory() {
    try {
      const resp = await fetch(HISTORY_URL, {
        method: 'GET',
        credentials: 'same-origin',
        headers: { Accept: 'application/json' },
      });
      if (resp.status === 503) {
        setStatus(false, 'Support assistant offline');
        return;
      }
      if (!resp.ok) return;
      const data = await resp.json();
      setStatus(true, 'AI Customer Support');
      if (Array.isArray(data.messages) && data.messages.length > 0) {
        messagesEl.innerHTML = '';
        const divider = document.createElement('div');
        divider.className = 'support-chat-divider';
        const span = document.createElement('span');
        span.textContent = 'Previous Conversation';
        divider.appendChild(span);
        messagesEl.appendChild(divider);

        data.messages.forEach((msg) => {
          appendMessage(
            msg.content,
            msg.role === 'user' ? 'user' : 'bot',
            { timeLabel: 'Saved' }
          );
        });
      }
    } catch {
      setStatus(false, 'Support assistant offline');
    }
  }

  async function sendMessage(rawMessage) {
    const question = String(rawMessage || '').trim();
    if (!question || isBusy) return;

    isBusy = true;
    sendBtn.disabled = true;
    inputEl.value = '';
    appendMessage(question, 'user');
    showTyping();

    try {
      const resp = await fetch(API_BASE, {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          'X-CSRFToken': getCsrfToken(),
        },
        body: JSON.stringify({ question }),
      });

      let data = {};
      try {
        data = await resp.json();
      } catch {
        data = {};
      }

      if (!resp.ok || !data.answer) {
        if (resp.status >= 500) {
          setStatus(false, 'Temporarily unavailable');
        }
        appendMessage(
          data.error || "Sorry, I'm unable to respond right now. Please try again in a moment.",
          'bot',
          { isError: true }
        );
        return;
      }

      setStatus(true, 'AI Customer Support');
      appendMessage(data.answer, 'bot');
    } catch {
      setStatus(false, 'Connection issue');
      appendMessage(
        "Sorry, I couldn't reach our support assistant right now. Please check your connection and try again.",
        'bot',
        { isError: true }
      );
    } finally {
      hideTyping();
      isBusy = false;
      sendBtn.disabled = false;
      if (chatWindow.classList.contains('is-open')) {
        inputEl.focus({ preventScroll: true });
      }
    }
  }

  async function clearConversation() {
    if (isBusy) return;
    isBusy = true;
    if (clearBtn) clearBtn.disabled = true;

    try {
      await fetch(HISTORY_URL, {
        method: 'DELETE',
        credentials: 'same-origin',
        headers: {
          Accept: 'application/json',
          'X-CSRFToken': getCsrfToken(),
        },
      });
    } catch {
      // Still reset local view and rely on rotated session ID next turn
    } finally {
      renderWelcomeState();
      isBusy = false;
      if (clearBtn) clearBtn.disabled = false;
      inputEl.focus({ preventScroll: true });
    }
  }

  toggleBtn.addEventListener('click', () => {
    if (chatWindow.classList.contains('is-open')) closeChat();
    else openChat();
  });

  if (closeBtn) {
    closeBtn.addEventListener('click', () => {
      closeChat();
      toggleBtn.focus({ preventScroll: true });
    });
  }

  if (clearBtn) {
    clearBtn.addEventListener('click', clearConversation);
  }

  chatForm.addEventListener('submit', (e) => {
    e.preventDefault();
    sendMessage(inputEl.value);
  });

  messagesEl.querySelectorAll('.support-chat-quick-btn').forEach((btn) => {
    btn.addEventListener('click', () => sendMessage(btn.dataset.question));
  });

  // Close support chat if AI Finder button is clicked
  const aiFab = document.getElementById('ai-fab-btn');
  if (aiFab) {
    aiFab.addEventListener('click', () => {
      if (chatWindow.classList.contains('is-open')) closeChat();
    });
  }

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && chatWindow.classList.contains('is-open')) {
      closeChat();
      toggleBtn.focus({ preventScroll: true });
    }
  });
})();
