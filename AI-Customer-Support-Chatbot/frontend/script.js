
const API_URL = "http://127.0.0.1:8000";

const chatToggle = document.getElementById("chat-toggle");
const chatWindow = document.getElementById("chat-window");

const closeChat = document.getElementById("close-chat");
const clearChat = document.getElementById("clear-chat");

const chatForm = document.getElementById("chat-form");
const userInput = document.getElementById("user-input");

const chatMessages = document.getElementById("chat-messages");
const sendBtn = document.getElementById("send-btn");

// Keep one conversation ID per browser chat. Clearing chat starts a fresh session.
const SESSION_STORAGE_KEY = "ayodhya_fashion_chat_session_id";
let sessionId = localStorage.getItem(SESSION_STORAGE_KEY);

function createSessionId() {
    return (crypto.randomUUID)
        ? crypto.randomUUID()
        : "session-" + Date.now() + "-" + Math.random().toString(16).slice(2);
}

function startNewSession() {
    sessionId = createSessionId();
    localStorage.setItem(SESSION_STORAGE_KEY, sessionId);
}


// ==========================================
// 1. OPEN AND CLOSE CHAT WINDOW
// ==========================================

function toggleChat() {

    const isOpen = chatWindow.classList.toggle("open");

    chatToggle.setAttribute("aria-expanded", isOpen);

    chatWindow.setAttribute("aria-hidden", !isOpen);

    if (isOpen) {
        userInput.focus();
    }
}

chatToggle.addEventListener("click", toggleChat);

closeChat.addEventListener("click", () => {

    chatWindow.classList.remove("open");

    chatToggle.setAttribute("aria-expanded", "false");

    chatWindow.setAttribute("aria-hidden", "true");

});


// ==========================================
// 2. DISPLAY CURRENT TIME
// ==========================================

function getCurrentTime() {

    return new Date().toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit"
    });

}


// ==========================================
// 3. ADD MESSAGE TO CHAT
// ==========================================

function addMessage(message, sender) {

    const messageRow = document.createElement("div");

    messageRow.className = `message-row ${sender}-row`;

    if (sender === "bot") {

        const avatar = document.createElement("div");

        avatar.className = "message-avatar";

        avatar.textContent = "AF";

        messageRow.appendChild(avatar);

    }

    const content = document.createElement("div");

    content.className = "message-content";

    const bubble = document.createElement("div");

    bubble.className = `message-bubble ${sender}-bubble`;

    // textContent prevents HTML/script injection
    bubble.textContent = message;

    const time = document.createElement("span");

    time.className = "message-time";

    time.textContent = getCurrentTime();

    content.appendChild(bubble);

    content.appendChild(time);

    messageRow.appendChild(content);

    chatMessages.appendChild(messageRow);

    chatMessages.scrollTop = chatMessages.scrollHeight;

}


// ==========================================
// 4. SHOW TYPING INDICATOR
// ==========================================

function showTyping() {

    const typingRow = document.createElement("div");

    typingRow.className = "message-row bot-row";

    typingRow.id = "typing-indicator";

    const avatar = document.createElement("div");

    avatar.className = "message-avatar";

    avatar.textContent = "AF";

    const typing = document.createElement("div");

    typing.className = "typing-indicator";

    for (let i = 0; i < 3; i++) {

        const dot = document.createElement("span");

        typing.appendChild(dot);

    }

    typingRow.appendChild(avatar);

    typingRow.appendChild(typing);

    chatMessages.appendChild(typingRow);

    chatMessages.scrollTop = chatMessages.scrollHeight;

}


function hideTyping() {

    const typing = document.getElementById(
        "typing-indicator"
    );

    if (typing) {
        typing.remove();
    }

}


// ==========================================
// 5. SEND MESSAGE TO FASTAPI
// ==========================================

async function sendMessage(message) {

    const question = message.trim();

    if (!question || sendBtn.disabled) {
        return;
    }

    // Display customer message
    addMessage(question, "user");

    // Clear input
    userInput.value = "";

    // Disable button during API request
    sendBtn.disabled = true;

    showTyping();

    try {

        const response = await fetch(
            `${API_URL}/chat`,
            {
                method: "POST",

                headers: {
                    "Content-Type": "application/json"
                },

                body: JSON.stringify({
                    question: question,
                    session_id: sessionId
                })
            }
        );

        const data = await response.json();

        if (!response.ok) {

            throw new Error(
                data.detail || "Unable to process your request."
            );

        }

        if (!data.answer) {

            throw new Error("No answer received from chatbot.");

        }

        // Keep the server-issued ID (important when this is the first message).
        if (data.session_id && data.session_id !== sessionId) {
            sessionId = data.session_id;
            localStorage.setItem(SESSION_STORAGE_KEY, sessionId);
        }

        // Display Gemini response
        addMessage(data.answer, "bot");

    }

    catch (error) {

        console.error("Chatbot Error:", error);

        addMessage(
            "Sorry, I'm unable to connect right now. Please try again in a moment.",
            "bot"
        );

    }

    finally {

        hideTyping();

        sendBtn.disabled = false;

        userInput.focus();

    }

}


// ==========================================
// 6. HANDLE CHAT FORM SUBMISSION
// ==========================================

chatForm.addEventListener("submit", function(event) {

    event.preventDefault();

    const message = userInput.value.trim();

    sendMessage(message);

});


// ==========================================
// 7. QUICK QUESTION BUTTONS
// ==========================================

document.querySelectorAll(".quick-btn").forEach(button => {

    button.addEventListener("click", function() {

        const question = this.dataset.question;

        sendMessage(question);

    });

});


// ==========================================
// 8. CLEAR CHAT
// ==========================================

clearChat.addEventListener("click", async function() {

    if (sendBtn.disabled) {
        return;
    }

    // Delete this conversation's saved messages, then begin a new session.
    try {
        if (sessionId) {
            await fetch(`${API_URL}/history/${encodeURIComponent(sessionId)}`, {
                method: "DELETE"
            });
        }
    } catch (error) {
        console.error("Unable to clear saved conversation:", error);
    }

    startNewSession();
    chatMessages.innerHTML = "";

    const welcome = document.createElement("div");

    welcome.className = "message-row bot-row";

    const avatar = document.createElement("div");

    avatar.className = "message-avatar";

    avatar.textContent = "AF";

    const content = document.createElement("div");

    content.className = "message-content";

    const bubble = document.createElement("div");

    bubble.className = "message-bubble bot-bubble";

    bubble.textContent =
        "Hello! Welcome to Ayodhya Fashion. How can I help you today?";

    content.appendChild(bubble);

    const time = document.createElement("span");

    time.className = "message-time";

    time.textContent = "Just now";

    content.appendChild(time);

    welcome.appendChild(avatar);

    welcome.appendChild(content);

    chatMessages.appendChild(welcome);

    // Re-create quick questions
    const quickQuestions = document.createElement("div");

    quickQuestions.className = "quick-questions";

    const heading = document.createElement("p");

    heading.textContent = "How can I help you?";

    quickQuestions.appendChild(heading);

    const questions = [
        ["Return a product", "How can I return a product?"],
        ["Track my order", "How can I track my order?"],
        ["Payments & Refunds", "What are the payment and refund policies?"],
        ["Shipping & Delivery", "What is the shipping and delivery policy?"]
    ];

    questions.forEach(([label, question]) => {

        const button = document.createElement("button");

        button.className = "quick-btn";

        button.textContent = label;

        button.dataset.question = question;

        button.addEventListener("click", () => {
            sendMessage(question);
        });

        quickQuestions.appendChild(button);

    });

    chatMessages.appendChild(quickQuestions);

});


/* ==========================================
   9. RESTORE SAVED CONVERSATION
   ========================================== */

async function restoreConversation() {
    if (!sessionId) {
        startNewSession();
        return;
    }

    try {
        const response = await fetch(
            `${API_URL}/history/${encodeURIComponent(sessionId)}`
        );
        if (!response.ok) return;

        const data = await response.json();
        if (!Array.isArray(data.messages) || data.messages.length === 0) return;

        // Replace the initial welcome/quick-question content with saved messages.
        chatMessages.innerHTML = "";
        data.messages.forEach(item => {
            addMessage(item.content, item.role === "user" ? "user" : "bot");
        });
    } catch (error) {
        console.error("Unable to restore conversation:", error);
    }
}

restoreConversation();
