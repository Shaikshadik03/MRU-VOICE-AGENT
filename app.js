// DOM Elements
const settingsBtn = document.getElementById('settingsBtn');
const closeSettingsBtn = document.getElementById('closeSettingsBtn');
const settingsModal = document.getElementById('settingsModal');
const saveSettingsBtn = document.getElementById('saveSettingsBtn');
const apiKeyInput = document.getElementById('apiKey');
const systemPromptInput = document.getElementById('systemPrompt');

const callBtn = document.getElementById('callBtn');
const callBtnText = document.getElementById('callBtnText');
const voiceOrb = document.getElementById('voiceOrb');
const statusText = document.getElementById('statusText');
const userTranscript = document.getElementById('userTranscript');
const aiTranscript = document.getElementById('aiTranscript');

// State
let isCallActive = false;
let isListening = false;
let apiKey = localStorage.getItem('geminiApiKey') || '';
let systemPrompt = localStorage.getItem('systemPrompt') || systemPromptInput.value;
let chatHistory = [];

// Initialize Settings
apiKeyInput.value = apiKey;
if (localStorage.getItem('systemPrompt')) {
    systemPromptInput.value = systemPrompt;
}

// Settings Modal Logic
settingsBtn.addEventListener('click', () => {
    settingsModal.classList.add('active');
});

closeSettingsBtn.addEventListener('click', () => {
    settingsModal.classList.remove('active');
});

saveSettingsBtn.addEventListener('click', () => {
    apiKey = apiKeyInput.value.trim();
    systemPrompt = systemPromptInput.value.trim();
    localStorage.setItem('geminiApiKey', apiKey);
    localStorage.setItem('systemPrompt', systemPrompt);
    settingsModal.classList.remove('active');
    
    // Reset history if prompt changed
    chatHistory = [];
});

// Speech Recognition Setup (Browser native)
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
let recognition = null;

if (SpeechRecognition) {
    recognition = new SpeechRecognition();
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.lang = 'en-US';

    recognition.onstart = function() {
        isListening = true;
        voiceOrb.classList.add('listening');
        statusText.textContent = 'Listening...';
        userTranscript.textContent = '...';
    };

    recognition.onresult = function(event) {
        let interimTranscript = '';
        let finalTranscript = '';

        for (let i = event.resultIndex; i < event.results.length; ++i) {
            if (event.results[i].isFinal) {
                finalTranscript += event.results[i][0].transcript;
            } else {
                interimTranscript += event.results[i][0].transcript;
            }
        }
        
        if (finalTranscript) {
            userTranscript.textContent = finalTranscript;
            handleUserMessage(finalTranscript);
        } else {
            userTranscript.textContent = interimTranscript;
        }
    };

    recognition.onerror = function(event) {
        console.error('Speech recognition error', event.error);
        if (isCallActive) {
            // Auto restart listening after error if call is still active
            setTimeout(() => startListening(), 1000);
        }
    };

    recognition.onend = function() {
        isListening = false;
        voiceOrb.classList.remove('listening');
        // If call is active but we aren't speaking and didn't just trigger a fetch, restart
        if (isCallActive && !window.speechSynthesis.speaking && statusText.textContent !== 'Thinking...') {
            startListening();
        }
    };
} else {
    alert("Speech Recognition API is not supported in this browser. Please use Chrome.");
}

function startListening() {
    if (recognition && !isListening && isCallActive && !window.speechSynthesis.speaking) {
        try {
            recognition.start();
        } catch (e) {
            console.error(e);
        }
    }
}

function stopListening() {
    if (recognition && isListening) {
        recognition.stop();
    }
}

// Gemini API Integration
async function handleUserMessage(text) {
    if (!apiKey) {
        aiTranscript.textContent = "Please set your Gemini API key in settings.";
        settingsModal.classList.add('active');
        endCall();
        return;
    }

    stopListening();
    statusText.textContent = 'Thinking...';
    voiceOrb.classList.add('active');

    // Add user message to history
    chatHistory.push({
        role: "user",
        parts: [{ text: text }]
    });

    try {
        const response = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key=${apiKey}`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                system_instruction: {
                    parts: [{ text: systemPrompt }]
                },
                contents: chatHistory,
                generationConfig: {
                    maxOutputTokens: 150, // Keep responses short for voice
                    temperature: 0.7
                }
            })
        });

        const data = await response.json();
        
        if (data.error) {
            throw new Error(data.error.message);
        }

        const reply = data.candidates[0].content.parts[0].text;
        
        // Add AI response to history
        chatHistory.push({
            role: "model",
            parts: [{ text: reply }]
        });

        aiTranscript.textContent = reply;
        speak(reply);

    } catch (error) {
        console.error('API Error:', error);
        aiTranscript.textContent = "Error: " + error.message;
        statusText.textContent = 'Error';
        setTimeout(startListening, 5000);
    }
}

// Text to Speech
function speak(text) {
    if (!('speechSynthesis' in window)) return;
    
    // Clean text of markdown or emojis that shouldn't be read
    const cleanText = text.replace(/[*#]/g, '');

    const utterance = new SpeechSynthesisUtterance(cleanText);
    
    // Try to get a good female voice
    const voices = window.speechSynthesis.getVoices();
    const preferredVoice = voices.find(v => v.name.includes('Google US English') || v.name.includes('Samantha') || v.name.includes('Female'));
    if (preferredVoice) utterance.voice = preferredVoice;

    utterance.rate = 1.0;
    utterance.pitch = 1.0;

    utterance.onstart = () => {
        statusText.textContent = 'Speaking...';
        voiceOrb.classList.add('active');
        voiceOrb.classList.remove('listening');
    };

    utterance.onend = () => {
        voiceOrb.classList.remove('active');
        if (isCallActive) {
            startListening(); // Resume listening after speaking
        }
    };

    window.speechSynthesis.speak(utterance);
}

// Handle voice loading
window.speechSynthesis.onvoiceschanged = () => {
    // Just to ensure voices are loaded
    window.speechSynthesis.getVoices();
};

// Call Controls
function startCall() {
    isCallActive = true;
    chatHistory = []; // Reset conversation
    
    callBtn.classList.remove('start-call');
    callBtn.classList.add('end-call');
    callBtn.innerHTML = '<i class="ph-fill ph-phone-x"></i><span id="callBtnText">End Call</span>';
    
    voiceOrb.classList.add('active');
    
    // Welcome message
    const welcomeMsg = "Hello! I am the AI Admissions Counselor for Mallareddy University. How can I help you today?";
    aiTranscript.textContent = welcomeMsg;
    userTranscript.textContent = '...';
    
    // Note: We do NOT add this to chatHistory because Gemini API requires the first 
    // message in contents to be from the 'user'. By keeping history empty here, 
    // the user's first spoken words will correctly be the first 'user' message.

    speak(welcomeMsg);
}

function endCall() {
    isCallActive = false;
    stopListening();
    window.speechSynthesis.cancel(); // Stop speaking
    
    callBtn.classList.add('start-call');
    callBtn.classList.remove('end-call');
    callBtn.innerHTML = '<i class="ph-fill ph-phone-call"></i><span id="callBtnText">Start Call</span>';
    
    voiceOrb.classList.remove('active');
    voiceOrb.classList.remove('listening');
    
    statusText.textContent = 'Agent is offline';
    userTranscript.textContent = '...';
    aiTranscript.textContent = 'Ready to assist you.';
}

callBtn.addEventListener('click', () => {
    if (!isCallActive) {
        startCall();
    } else {
        endCall();
    }
});
