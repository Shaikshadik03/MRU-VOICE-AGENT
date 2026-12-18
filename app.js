// Purge any legacy client-side API key from earlier versions.
try {
    localStorage.removeItem('geminiApiKey');
} catch (_err) {
    // Ignore storage access errors in restricted environments.
}

const DEFAULT_SYSTEM_PROMPT =
    'You are an AI Admissions Counselor prototype for Malla Reddy University (MRU), ' +
    'Maisammaguda, Hyderabad. Answer prospective students politely and concisely in 1-3 short ' +
    'sentences suited for voice. Stick strictly to verified MRU programs and official contact ' +
    'channels, and direct students to mallareddyuniversity.ac.in or the enquiry/booking form ' +
    'for exact current fees and cutoffs.';

const MAX_MIC_RETRIES = 3;
const PERMANENT_MIC_ERRORS = new Set(['not-allowed', 'service-not-allowed', 'audio-capture']);

// DOM Elements
const settingsBtn = document.getElementById('settingsBtn');
const closeSettingsBtn = document.getElementById('closeSettingsBtn');
const settingsModal = document.getElementById('settingsModal');
const saveSettingsBtn = document.getElementById('saveSettingsBtn');
const resetPromptBtn = document.getElementById('resetPromptBtn');
const modelSelect = document.getElementById('modelSelect');
const speechLangSelect = document.getElementById('speechLangSelect');
const speechRateRange = document.getElementById('speechRateRange');
const speechRateValue = document.getElementById('speechRateValue');
const systemPromptInput = document.getElementById('systemPrompt');
const serverStatusText = document.getElementById('serverStatusText');
const serverStatusBadge = document.getElementById('serverStatusBadge');

const infoBtn = document.getElementById('infoBtn');
const infoModal = document.getElementById('infoModal');
const closeInfoBtn = document.getElementById('closeInfoBtn');
const knowledgeModalBody = document.getElementById('knowledgeModalBody');

const enquiryOpenBtn = document.getElementById('enquiryOpenBtn');
const quickEnquiryBtn = document.getElementById('quickEnquiryBtn');
const quickBookingBtn = document.getElementById('quickBookingBtn');
const intakeModal = document.getElementById('intakeModal');
const closeIntakeBtn = document.getElementById('closeIntakeBtn');
const tabEnquiry = document.getElementById('tabEnquiry');
const tabAppointment = document.getElementById('tabAppointment');
const enquiryForm = document.getElementById('enquiryForm');
const appointmentForm = document.getElementById('appointmentForm');
const intakeFeedback = document.getElementById('intakeFeedback');
const enqProgramSelect = document.getElementById('enqProgram');
const apptProgramSelect = document.getElementById('apptProgram');
const apptDateInput = document.getElementById('apptDate');
const apptTimeSelect = document.getElementById('apptTime');

const callBtn = document.getElementById('callBtn');
const muteTtsBtn = document.getElementById('muteTtsBtn');
const muteTtsIcon = document.getElementById('muteTtsIcon');
const voiceOrb = document.getElementById('voiceOrb');
const statusText = document.getElementById('statusText');
const statusBanner = document.getElementById('statusBanner');
const userTranscript = document.getElementById('userTranscript');
const aiTranscript = document.getElementById('aiTranscript');
const transcriptContainer = document.getElementById('transcriptContainer');
const textChatForm = document.getElementById('textChatForm');
const textMessageInput = document.getElementById('textMessageInput');
const sendTextBtn = document.getElementById('sendTextBtn');

// Non-sensitive user preferences only (never credentials).
let systemPrompt = localStorage.getItem('mruSystemPrompt') || DEFAULT_SYSTEM_PROMPT;
let selectedModel = localStorage.getItem('mruGeminiModel') || 'gemini-4-hydrogen';
let speechLang = localStorage.getItem('mruSpeechLang') || 'en-IN';
let speechRate = parseFloat(localStorage.getItem('mruSpeechRate') || '1.0');
if (Number.isNaN(speechRate) || speechRate < 0.8 || speechRate > 1.3) speechRate = 1.0;

// Call lifecycle state
let isCallActive = false;
let isListening = false;
let isProcessingTurn = false;
let isTtsMuted = false;
let activeSessionId = null;
let activeAbortController = null;
let retryTimeoutId = null;
let ttsFallbackTimerId = null;
let micRetryCount = 0;
let maxHistoryTurns = 10;
let chatHistory = [];
let lastFocusedElement = null;
let knowledgeCache = null;

// Initialize settings controls
systemPromptInput.value = systemPrompt;
speechLangSelect.value = speechLang;
speechRateRange.value = String(speechRate);
speechRateValue.textContent = speechRate.toFixed(1);

speechRateRange.addEventListener('input', () => {
    speechRateValue.textContent = parseFloat(speechRateRange.value).toFixed(1);
});

resetPromptBtn.addEventListener('click', () => {
    systemPromptInput.value = DEFAULT_SYSTEM_PROMPT;
});

function generateSessionId() {
    if (window.crypto && typeof window.crypto.randomUUID === 'function') {
        return `call-${window.crypto.randomUUID()}`;
    }
    return `call-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function showBanner(message, isError = false) {
    if (!message) {
        statusBanner.textContent = '';
        statusBanner.classList.add('hidden');
        statusBanner.classList.remove('error');
        return;
    }
    statusBanner.textContent = message;
    statusBanner.classList.remove('hidden');
    statusBanner.classList.toggle('error', isError);
}

function clearTimers() {
    if (retryTimeoutId !== null) {
        clearTimeout(retryTimeoutId);
        retryTimeoutId = null;
    }
    if (ttsFallbackTimerId !== null) {
        clearTimeout(ttsFallbackTimerId);
        ttsFallbackTimerId = null;
    }
}

function updateTranscripts(userText, aiText) {
    if (userText !== null) userTranscript.textContent = userText;
    if (aiText !== null) aiTranscript.textContent = aiText;
    transcriptContainer.scrollTop = transcriptContainer.scrollHeight;
}

function setCallButtonState(active) {
    if (active) {
        callBtn.classList.remove('start-call');
        callBtn.classList.add('end-call');
        callBtn.innerHTML =
            '<i class="ph-fill ph-phone-x" aria-hidden="true"></i><span id="callBtnText">End Call</span>';
    } else {
        callBtn.classList.add('start-call');
        callBtn.classList.remove('end-call');
        callBtn.innerHTML =
            '<i class="ph-fill ph-phone-call" aria-hidden="true"></i><span id="callBtnText">Start Call</span>';
    }
}

// Accessible modal helpers
const MODALS = [settingsModal, intakeModal, infoModal];

function openModal(modal, focusTarget = null) {
    MODALS.forEach((m) => {
        if (m !== modal) closeModal(m, false);
    });
    lastFocusedElement = document.activeElement;
    modal.classList.add('active');
    modal.setAttribute('aria-hidden', 'false');
    const target = focusTarget || modal.querySelector('button, input, select, textarea');
    if (target) target.focus();
}

function closeModal(modal, restoreFocus = true) {
    if (!modal.classList.contains('active')) return;
    modal.classList.remove('active');
    modal.setAttribute('aria-hidden', 'true');
    if (restoreFocus && lastFocusedElement && typeof lastFocusedElement.focus === 'function') {
        lastFocusedElement.focus();
        lastFocusedElement = null;
    }
}

document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
        MODALS.forEach((m) => closeModal(m));
    }
});

MODALS.forEach((modal) => {
    modal.addEventListener('click', (event) => {
        if (event.target === modal) closeModal(modal);
    });
});

settingsBtn.addEventListener('click', () => openModal(settingsModal, modelSelect));
closeSettingsBtn.addEventListener('click', () => closeModal(settingsModal));
saveSettingsBtn.addEventListener('click', () => {
    systemPrompt = systemPromptInput.value.trim() || DEFAULT_SYSTEM_PROMPT;
    selectedModel = modelSelect.value || selectedModel;
    speechLang = speechLangSelect.value || 'en-IN';
    speechRate = parseFloat(speechRateRange.value) || 1.0;

    localStorage.setItem('mruSystemPrompt', systemPrompt);
    localStorage.setItem('mruGeminiModel', selectedModel);
    localStorage.setItem('mruSpeechLang', speechLang);
    localStorage.setItem('mruSpeechRate', String(speechRate));

    if (recognition) {
        recognition.lang = speechLang;
    }

    chatHistory = [];
    closeModal(settingsModal);
});

infoBtn.addEventListener('click', () => openModal(infoModal, closeInfoBtn));
closeInfoBtn.addEventListener('click', () => closeModal(infoModal));

function switchIntakeTab(tab) {
    const showEnquiry = tab === 'enquiry';
    tabEnquiry.classList.toggle('active', showEnquiry);
    tabEnquiry.setAttribute('aria-selected', String(showEnquiry));
    tabAppointment.classList.toggle('active', !showEnquiry);
    tabAppointment.setAttribute('aria-selected', String(!showEnquiry));

    enquiryForm.classList.toggle('hidden', !showEnquiry);
    appointmentForm.classList.toggle('hidden', showEnquiry);
    intakeFeedback.classList.add('hidden');
}

function openIntake(tab = 'enquiry') {
    switchIntakeTab(tab);
    openModal(intakeModal, tab === 'enquiry' ? document.getElementById('enqName') : document.getElementById('apptName'));
}

enquiryOpenBtn.addEventListener('click', () => openIntake('enquiry'));
quickEnquiryBtn.addEventListener('click', () => openIntake('enquiry'));
quickBookingBtn.addEventListener('click', () => openIntake('appointment'));
closeIntakeBtn.addEventListener('click', () => closeModal(intakeModal));
tabEnquiry.addEventListener('click', () => switchIntakeTab('enquiry'));
tabAppointment.addEventListener('click', () => switchIntakeTab('appointment'));

// Speech Recognition Setup (Browser Native)
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
let recognition = null;

if (SpeechRecognition) {
    recognition = new SpeechRecognition();
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.lang = speechLang;

    recognition.onstart = function () {
        if (!isCallActive) return;
        isListening = true;
        voiceOrb.classList.add('listening');
        voiceOrb.classList.remove('active');
        statusText.textContent = 'Listening...';
        userTranscript.textContent = '...';
    };

    recognition.onresult = function (event) {
        if (!isCallActive) return;
        let interimTranscript = '';
        let finalTranscript = '';

        for (let i = event.resultIndex; i < event.results.length; ++i) {
            if (event.results[i].isFinal) {
                finalTranscript += event.results[i][0].transcript;
            } else {
                interimTranscript += event.results[i][0].transcript;
            }
        }

        if (finalTranscript.trim()) {
            micRetryCount = 0;
            showBanner('');
            updateTranscripts(finalTranscript.trim(), null);
            handleUserMessage(finalTranscript.trim());
        } else if (interimTranscript) {
            updateTranscripts(interimTranscript, null);
        }
    };

    recognition.onerror = function (event) {
        isListening = false;
        voiceOrb.classList.remove('listening');
        const errCode = event && event.error ? String(event.error) : 'unknown';

        if (!isCallActive) return;

        if (PERMANENT_MIC_ERRORS.has(errCode)) {
            showBanner(
                'Microphone permission denied or unavailable. Allow mic access in browser settings or type your question below.',
                true
            );
            statusText.textContent = 'Mic unavailable — type below';
            textMessageInput.focus();
            return;
        }

        micRetryCount += 1;
        if (micRetryCount > MAX_MIC_RETRIES) {
            showBanner(
                'Voice recognition paused after repeated interruptions. Type your question below or restart the call.',
                false
            );
            statusText.textContent = 'Type below or restart';
            return;
        }

        const sessionSnapshot = activeSessionId;
        clearTimers();
        retryTimeoutId = setTimeout(() => {
            retryTimeoutId = null;
            if (isCallActive && sessionSnapshot === activeSessionId && !isProcessingTurn) {
                startListening();
            }
        }, 900);
    };

    recognition.onend = function () {
        isListening = false;
        voiceOrb.classList.remove('listening');
        const speaking = 'speechSynthesis' in window && window.speechSynthesis.speaking;
        if (
            isCallActive &&
            !speaking &&
            !isProcessingTurn &&
            micRetryCount === 0 &&
            statusBanner.classList.contains('hidden')
        ) {
            startListening();
        }
    };
} else {
    showBanner(
        'Voice input is not supported in this browser. Use the text box below to chat with the counselor.',
        false
    );
}

function startListening() {
    const speaking = 'speechSynthesis' in window && window.speechSynthesis.speaking;
    if (!recognition || isListening || !isCallActive || speaking || isProcessingTurn) {
        return;
    }
    try {
        recognition.lang = speechLang;
        recognition.start();
    } catch (_err) {
        // Ignore InvalidStateError if browser has not completed previous stop cycle.
    }
}

function stopListening() {
    if (recognition && isListening) {
        try {
            recognition.stop();
        } catch (_err) {
            // Ignore stop errors when recognition already ended.
        }
        isListening = false;
        voiceOrb.classList.remove('listening');
    }
}

function trimHistory() {
    const maxMessages = maxHistoryTurns * 2;
    if (chatHistory.length > maxMessages) {
        chatHistory = chatHistory.slice(-maxMessages);
    }
    while (chatHistory.length > 0 && chatHistory[0].role !== 'user') {
        chatHistory.shift();
    }
}

function cancelPendingChatRequest() {
    if (activeAbortController) {
        activeAbortController.abort();
        activeAbortController = null;
    }
}

// Text-to-Speech with graceful fallback & session isolation
function speak(text, sessionSnapshot) {
    const canSpeak = 'speechSynthesis' in window && !isTtsMuted;
    if (!canSpeak) {
        voiceOrb.classList.remove('active');
        if (isCallActive && sessionSnapshot === activeSessionId) {
            statusText.textContent = recognition ? 'Ready (Voice Muted)' : 'Text mode active';
            startListening();
        }
        return;
    }

    try {
        window.speechSynthesis.cancel();
    } catch (_err) {
        // Ignore cancel errors on unsupported browsers.
    }

    const cleanText = text.replace(/[*#`_]/g, '').trim();
    if (!cleanText) return;

    const utterance = new SpeechSynthesisUtterance(cleanText);
    try {
        const voices = window.speechSynthesis.getVoices();
        const preferredVoice = voices.find(
            (v) =>
                v.lang === speechLang ||
                v.name.includes('Google') ||
                v.name.includes('Samantha') ||
                v.name.includes('Natural')
        );
        if (preferredVoice) utterance.voice = preferredVoice;
    } catch (_err) {
        // Fallback to browser default voice.
    }

    utterance.lang = speechLang;
    utterance.rate = speechRate;
    utterance.pitch = 1.0;

    let finished = false;
    const finishSpeech = () => {
        if (finished) return;
        finished = true;
        clearTimers();
        voiceOrb.classList.remove('active');
        if (isCallActive && sessionSnapshot === activeSessionId && !isProcessingTurn) {
            statusText.textContent = recognition ? 'Listening...' : 'Text mode active';
            startListening();
        }
    };

    utterance.onstart = () => {
        if (!isCallActive || sessionSnapshot !== activeSessionId) {
            try {
                window.speechSynthesis.cancel();
            } catch (_err) {
                // Ignore
            }
            return;
        }
        statusText.textContent = 'Speaking...';
        voiceOrb.classList.add('active');
        voiceOrb.classList.remove('listening');
    };

    utterance.onend = finishSpeech;
    utterance.onerror = () => {
        showBanner('Audio playback failed in this browser. Responses remain readable above.', false);
        finishSpeech();
    };

    // Guard against browsers where speechSynthesis never fires onend.
    const estimatedMs = Math.min(20000, Math.max(4000, cleanText.length * 95));
    ttsFallbackTimerId = setTimeout(finishSpeech, estimatedMs);

    try {
        window.speechSynthesis.speak(utterance);
    } catch (_err) {
        finishSpeech();
    }
}

if ('speechSynthesis' in window) {
    window.speechSynthesis.onvoiceschanged = () => {
        try {
            window.speechSynthesis.getVoices();
        } catch (_err) {
            // Ignore
        }
    };
}

// Backend Chat Integration
async function handleUserMessage(text) {
    const cleanText = (text || '').trim();
    if (!cleanText) return;

    if (!navigator.onLine) {
        showBanner('You appear to be offline. Reconnect to the internet and try again.', true);
        statusText.textContent = 'Offline';
        return;
    }

    if (!isCallActive || !activeSessionId) {
        startCall(false);
    }

    const sessionSnapshot = activeSessionId;
    cancelPendingChatRequest();
    clearTimers();
    stopListening();
    if ('speechSynthesis' in window) {
        try {
            window.speechSynthesis.cancel();
        } catch (_err) {
            // Ignore
        }
    }

    isProcessingTurn = true;
    sendTextBtn.disabled = true;
    statusText.textContent = 'Thinking...';
    voiceOrb.classList.add('active');
    voiceOrb.classList.remove('listening');
    updateTranscripts(cleanText, null);

    const controller = new AbortController();
    activeAbortController = controller;

    trimHistory();
    const historySnapshot = chatHistory.slice();

    try {
        const response = await fetch('/api/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            signal: controller.signal,
            body: JSON.stringify({
                session_id: sessionSnapshot,
                message: cleanText,
                history: historySnapshot,
                system_prompt: systemPrompt,
                model: selectedModel,
            }),
        });

        let data = null;
        try {
            data = await response.json();
        } catch (_err) {
            throw new Error(`Unexpected response from server (HTTP ${response.status}).`);
        }

        if (!isCallActive || sessionSnapshot !== activeSessionId) {
            return;
        }

        if (!response.ok) {
            const detail =
                data && typeof data.detail === 'string'
                    ? data.detail
                    : `Request failed (HTTP ${response.status}).`;
            throw new Error(detail);
        }

        if (!data || typeof data.reply !== 'string' || !data.reply.trim()) {
            throw new Error('Server returned an empty or invalid reply.');
        }

        const reply = data.reply.trim();
        chatHistory.push({ role: 'user', text: cleanText });
        chatHistory.push({ role: 'model', text: reply });
        trimHistory();

        showBanner('');
        updateTranscripts(null, reply);
        isProcessingTurn = false;
        speak(reply, sessionSnapshot);
    } catch (error) {
        if (error && error.name === 'AbortError') {
            return;
        }
        if (!isCallActive || sessionSnapshot !== activeSessionId) {
            return;
        }
        isProcessingTurn = false;
        voiceOrb.classList.remove('active');
        const message =
            error && error.message ? error.message : 'Unable to reach counseling backend.';
        showBanner(message, true);
        updateTranscripts(null, `Error: ${message}`);
        statusText.textContent = 'Error — ready for text or retry';
    } finally {
        if (activeAbortController === controller) {
            activeAbortController = null;
        }
        sendTextBtn.disabled = false;
    }
}

function startCall(speakGreeting = true) {
    cancelPendingChatRequest();
    clearTimers();
    if ('speechSynthesis' in window) {
        try {
            window.speechSynthesis.cancel();
        } catch (_err) {
            // Ignore
        }
    }

    activeSessionId = generateSessionId();
    isCallActive = true;
    isProcessingTurn = false;
    micRetryCount = 0;
    chatHistory = [];
    showBanner('');

    setCallButtonState(true);
    voiceOrb.classList.add('active');

    const welcomeMsg =
        'Hello! I am the AI Admissions Counselor prototype for Malla Reddy University. How can I help you today?';
    updateTranscripts('...', welcomeMsg);

    if (speakGreeting) {
        statusText.textContent = 'Connected';
        speak(welcomeMsg, activeSessionId);
    } else {
        statusText.textContent = recognition ? 'Listening...' : 'Text mode active';
    }
}

function endCall() {
    const endingSessionId = activeSessionId;
    const completedTurns = Math.floor(chatHistory.length / 2);

    isCallActive = false;
    isProcessingTurn = false;
    activeSessionId = null;
    micRetryCount = 0;

    cancelPendingChatRequest();
    clearTimers();
    stopListening();

    if ('speechSynthesis' in window) {
        try {
            window.speechSynthesis.cancel();
        } catch (_err) {
            // Ignore
        }
    }

    setCallButtonState(false);
    voiceOrb.classList.remove('active');
    voiceOrb.classList.remove('listening');

    statusText.textContent = 'Agent is offline';
    updateTranscripts('...', 'Ready to assist you with Malla Reddy University admissions.');
    sendTextBtn.disabled = false;

    if (endingSessionId) {
        fetch('/api/calls/end', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                session_id: endingSessionId,
                turn_count: completedTurns,
            }),
        }).catch(() => {
            // Best-effort session log closure.
        });
    }
}

callBtn.addEventListener('click', () => {
    if (!isCallActive) {
        startCall(true);
    } else {
        endCall();
    }
});

muteTtsBtn.addEventListener('click', () => {
    isTtsMuted = !isTtsMuted;
    muteTtsBtn.setAttribute('aria-pressed', String(isTtsMuted));
    muteTtsBtn.setAttribute('aria-label', isTtsMuted ? 'Unmute voice output' : 'Mute voice output');
    muteTtsIcon.className = isTtsMuted ? 'ph ph-speaker-x' : 'ph ph-speaker-high';
    if (isTtsMuted && 'speechSynthesis' in window) {
        try {
            window.speechSynthesis.cancel();
        } catch (_err) {
            // Ignore
        }
    }
});

textChatForm.addEventListener('submit', (event) => {
    event.preventDefault();
    const message = textMessageInput.value.trim();
    if (!message) return;
    textMessageInput.value = '';
    handleUserMessage(message);
});

window.addEventListener('offline', () => {
    showBanner('Network connection lost. Voice and chat requests require internet access.', true);
    if (isCallActive) {
        statusText.textContent = 'Offline';
    }
});

window.addEventListener('online', () => {
    showBanner('');
    if (isCallActive && !isProcessingTurn) {
        statusText.textContent = recognition ? 'Ready' : 'Text mode active';
    }
});

// Load server capabilities, verified university KB, and appointment slots
async function loadHealthConfig() {
    try {
        const res = await fetch('/api/health');
        if (!res.ok) throw new Error('Health check unavailable');
        const data = await res.json();

        maxHistoryTurns = data.max_history_turns || 10;
        const models = Array.isArray(data.allowed_models) && data.allowed_models.length
            ? data.allowed_models
            : [data.default_model || 'gemini-4-hydrogen'];

        modelSelect.innerHTML = '';
        models.forEach((modelName) => {
            const opt = document.createElement('option');
            opt.value = modelName;
            opt.textContent = modelName;
            modelSelect.appendChild(opt);
        });

        if (!models.includes(selectedModel)) {
            selectedModel = data.default_model || models[0];
        }
        modelSelect.value = selectedModel;

        if (data.ai_configured) {
            serverStatusBadge.textContent = 'Connected';
            serverStatusBadge.className = 'status-pill ok';
            serverStatusText.textContent = `Server-managed key active · DB: ${data.database_backend}`;
        } else if (data.demo_mode) {
            serverStatusBadge.textContent = 'Demo Mode';
            serverStatusBadge.className = 'status-pill warn';
            serverStatusText.textContent = `Offline KB demo responses active · DB: ${data.database_backend}`;
        } else {
            serverStatusBadge.textContent = 'Key Missing';
            serverStatusBadge.className = 'status-pill warn';
            serverStatusText.textContent = 'Set GEMINI_API_KEY on server (.env) to enable live AI replies.';
        }
    } catch (_err) {
        serverStatusBadge.textContent = 'Unavailable';
        serverStatusBadge.className = 'status-pill warn';
        serverStatusText.textContent = 'Could not reach backend health endpoint.';
        if (!modelSelect.options.length) {
            const fallback = document.createElement('option');
            fallback.value = selectedModel;
            fallback.textContent = selectedModel;
            modelSelect.appendChild(fallback);
        }
    }
}

function renderKnowledgeModal(kb) {
    knowledgeModalBody.innerHTML = '';

    const noticeSec = document.createElement('div');
    noticeSec.className = 'kb-section';
    const noticeTitle = document.createElement('h3');
    noticeTitle.textContent = 'Prototype Disclaimer';
    const noticeBody = document.createElement('p');
    noticeBody.textContent = `${kb.prototype_notice} (Last verified: ${kb.verified_at})`;
    noticeSec.append(noticeTitle, noticeBody);
    knowledgeModalBody.appendChild(noticeSec);

    const contactSec = document.createElement('div');
    contactSec.className = 'kb-section';
    const contactTitle = document.createElement('h3');
    contactTitle.textContent = 'Official Campus & Contacts';
    const addr = document.createElement('p');
    addr.textContent = kb.campus_address;
    const contactList = document.createElement('ul');
    const phones = (kb.official_contacts && kb.official_contacts.phones) || [];
    phones.forEach((phone) => {
        const li = document.createElement('li');
        li.textContent = `Admissions Phone: ${phone}`;
        contactList.appendChild(li);
    });
    const emailLi = document.createElement('li');
    emailLi.textContent = `Admissions Email: ${kb.official_contacts?.admissions_email || ''}`;
    contactList.appendChild(emailLi);
    const webLi = document.createElement('li');
    const link = document.createElement('a');
    link.href = kb.official_website;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.textContent = kb.official_website;
    webLi.append('Official Portal: ', link);
    contactList.appendChild(webLi);
    contactSec.append(contactTitle, addr, contactList);
    knowledgeModalBody.appendChild(contactSec);

    const programsSec = document.createElement('div');
    programsSec.className = 'kb-section';
    const progTitle = document.createElement('h3');
    progTitle.textContent = 'Verified Schools & Programs';
    const progList = document.createElement('ul');
    (kb.schools || []).forEach((school) => {
        const li = document.createElement('li');
        li.textContent = `${school.name}: ${(school.programs || []).join(', ')}`;
        progList.appendChild(li);
    });
    programsSec.append(progTitle, progList);
    knowledgeModalBody.appendChild(programsSec);

    const feeSec = document.createElement('div');
    feeSec.className = 'kb-section';
    const feeTitle = document.createElement('h3');
    feeTitle.textContent = 'Fees & Placements Guidance';
    const feeP = document.createElement('p');
    feeP.textContent = kb.fees_policy;
    const placeP = document.createElement('p');
    placeP.style.marginTop = '6px';
    placeP.textContent = kb.placements_overview;
    feeSec.append(feeTitle, feeP, placeP);
    knowledgeModalBody.appendChild(feeSec);
}

async function loadKnowledge() {
    try {
        const res = await fetch('/api/knowledge');
        if (!res.ok) throw new Error('Knowledge fetch failed');
        const kb = await res.json();
        knowledgeCache = kb;

        const programs = Array.isArray(kb.programs) ? kb.programs : [];
        [enqProgramSelect, apptProgramSelect].forEach((selectEl) => {
            selectEl.innerHTML = '';
            programs.forEach((program) => {
                const opt = document.createElement('option');
                opt.value = program;
                opt.textContent = program;
                selectEl.appendChild(opt);
            });
            const otherOpt = document.createElement('option');
            otherOpt.value = 'Other / General Admissions';
            otherOpt.textContent = 'Other / General Admissions';
            selectEl.appendChild(otherOpt);
        });

        renderKnowledgeModal(kb);
    } catch (_err) {
        knowledgeModalBody.innerHTML = '<p class="modal-desc">Unable to load verified knowledge base from server.</p>';
    }
}

async function refreshAvailableSlots() {
    const selectedDate = apptDateInput.value;
    if (!selectedDate) return;
    try {
        const res = await fetch(`/api/appointments/slots?date=${encodeURIComponent(selectedDate)}`);
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Could not load slots');

        apptTimeSelect.innerHTML = '';
        (data.slots || []).forEach((slot) => {
            const opt = document.createElement('option');
            opt.value = slot.time;
            opt.disabled = !slot.available;
            opt.textContent = slot.available ? slot.time : `${slot.time} (Booked)`;
            apptTimeSelect.appendChild(opt);
        });
        const firstAvailable = Array.from(apptTimeSelect.options).find((o) => !o.disabled);
        if (firstAvailable) {
            apptTimeSelect.value = firstAvailable.value;
        }
    } catch (_err) {
        const fallbackSlots = (knowledgeCache && knowledgeCache.time_slots) || [
            '10:00 AM',
            '11:30 AM',
            '02:00 PM',
            '03:30 PM',
            '05:00 PM',
        ];
        apptTimeSelect.innerHTML = '';
        fallbackSlots.forEach((time) => {
            const opt = document.createElement('option');
            opt.value = time;
            opt.textContent = time;
            apptTimeSelect.appendChild(opt);
        });
    }
}

function showFormFeedback(message, isError = false) {
    intakeFeedback.textContent = message;
    intakeFeedback.classList.remove('hidden', 'success', 'error');
    intakeFeedback.classList.add(isError ? 'error' : 'success');
}

enquiryForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const submitBtn = document.getElementById('submitEnquiryBtn');
    submitBtn.disabled = true;

    const payload = {
        session_id: activeSessionId,
        student_name: document.getElementById('enqName').value.trim(),
        phone: document.getElementById('enqPhone').value.trim(),
        email: document.getElementById('enqEmail').value.trim(),
        program_interest: enqProgramSelect.value,
        qualification: document.getElementById('enqQualification').value.trim(),
        message: document.getElementById('enqMessage').value.trim(),
    };

    try {
        const res = await fetch('/api/enquiries', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) {
            const detail = Array.isArray(data.detail)
                ? data.detail.map((e) => e.msg).join('; ')
                : data.detail || 'Could not submit enquiry.';
            throw new Error(detail);
        }
        enquiryForm.reset();
        showFormFeedback(`Enquiry submitted successfully! Reference ID: ${data.id.slice(0, 8)}`);
    } catch (err) {
        showFormFeedback(err.message || 'Failed to submit enquiry.', true);
    } finally {
        submitBtn.disabled = false;
    }
});

appointmentForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const submitBtn = document.getElementById('submitAppointmentBtn');
    submitBtn.disabled = true;

    const payload = {
        session_id: activeSessionId,
        student_name: document.getElementById('apptName').value.trim(),
        phone: document.getElementById('apptPhone').value.trim(),
        email: document.getElementById('apptEmail').value.trim(),
        program_interest: apptProgramSelect.value,
        preferred_date: apptDateInput.value,
        preferred_time: apptTimeSelect.value,
        counseling_mode: document.getElementById('apptMode').value,
        notes: document.getElementById('apptNotes').value.trim(),
    };

    try {
        const res = await fetch('/api/appointments', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) {
            const detail = Array.isArray(data.detail)
                ? data.detail.map((e) => e.msg).join('; ')
                : data.detail || 'Could not book appointment.';
            throw new Error(detail);
        }
        appointmentForm.reset();
        initAppointmentDate();
        await refreshAvailableSlots();
        showFormFeedback(
            `Counseling slot booked for ${data.preferred_date} at ${data.preferred_time} (Ref: ${data.id.slice(0, 8)}).`
        );
    } catch (err) {
        showFormFeedback(err.message || 'Failed to book appointment.', true);
    } finally {
        submitBtn.disabled = false;
    }
});

function initAppointmentDate() {
    const now = new Date();
    const localIsoDate = new Date(now.getTime() - now.getTimezoneOffset() * 60000)
        .toISOString()
        .slice(0, 10);
    apptDateInput.min = localIsoDate;
    apptDateInput.value = localIsoDate;
}

apptDateInput.addEventListener('change', refreshAvailableSlots);

// Initialize application state
initAppointmentDate();
loadHealthConfig();
loadKnowledge().then(refreshAvailableSlots);
