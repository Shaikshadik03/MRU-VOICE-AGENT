"""End-to-end Playwright browser tests covering all 10 audit acceptance checks."""

import datetime as dt
import json

from playwright.sync_api import sync_playwright


def _mock_speech_init_script(deny_mic: bool = False) -> str:
    return f"""
        // Seed legacy insecure localStorage key to prove app.js scrubs it on startup.
        localStorage.setItem('geminiApiKey', 'legacy-leaked-key-should-be-removed');

        window.__speechMock = {{
            startCount: 0,
            cancelCount: 0,
            spokenTexts: [],
            lastRecognition: null,
        }};

        class MockSpeechRecognition {{
            constructor() {{
                this.continuous = false;
                this.interimResults = true;
                this.lang = 'en-IN';
                window.__speechMock.lastRecognition = this;
            }}
            start() {{
                window.__speechMock.startCount += 1;
                if ({'true' if deny_mic else 'false'}) {{
                    setTimeout(() => {{
                        if (this.onerror) this.onerror({{ error: 'not-allowed' }});
                    }}, 15);
                }} else {{
                    if (this.onstart) this.onstart();
                }}
            }}
            stop() {{
                if (this.onend) this.onend();
            }}
        }}

        window.SpeechRecognition = MockSpeechRecognition;
        window.webkitSpeechRecognition = MockSpeechRecognition;

        // Deterministic silent SpeechSynthesis mock
        window.speechSynthesis = {{
            speaking: false,
            onvoiceschanged: null,
            getVoices: () => [],
            cancel: () => {{
                window.__speechMock.cancelCount += 1;
                window.speechSynthesis.speaking = false;
            }},
            speak: (utterance) => {{
                window.__speechMock.spokenTexts.push(utterance.text);
                window.speechSynthesis.speaking = true;
                if (utterance.onstart) utterance.onstart();
                setTimeout(() => {{
                    window.speechSynthesis.speaking = false;
                    if (utterance.onend) utterance.onend();
                }}, 25);
            }},
        }};
        window.SpeechSynthesisUtterance = function(text) {{
            this.text = text;
            this.lang = 'en-IN';
            this.rate = 1.0;
            this.pitch = 1.0;
        }};
    """


def test_e2e_voice_lifecycle_abort_isolation_security_and_layouts(live_server: str):
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)

        # 1) Desktop flow: secret scrubbing, start/end call, abort in-flight, fast restart isolation,
        #    invalid AI error, offline recovery, long conversation, verified KB, enquiry/booking, admin
        context = browser.new_context(viewport={"width": 1280, "height": 820})
        context.add_init_script(_mock_speech_init_script(deny_mic=False))
        page = context.new_page()

        page.goto(live_server, wait_until="domcontentloaded")
        page.wait_for_function("() => document.getElementById('modelSelect').options.length > 0")

        # Check 10: Legacy localStorage key scrubbed & no API key input exists in DOM
        assert page.evaluate("() => localStorage.getItem('geminiApiKey')") is None
        assert page.locator("#apiKey").count() == 0

        # Check 8: Verified admission info modal & zero unverified salary/fee hallucinations
        page.click("#infoBtn")
        page.wait_for_selector("#infoModal.active")
        kb_text = page.locator("#knowledgeModalBody").inner_text()
        assert "mallareddyuniversity.ac.in" in kb_text
        assert "+91-94971-94971" in kb_text
        assert "14 LPA" not in kb_text
        assert "1,00,000" not in kb_text
        page.keyboard.press("Escape")
        assert not page.locator("#infoModal").evaluate("el => el.classList.contains('active')")

        # Check 1: Start and end a voice conversation
        page.click("#callBtn")
        page.wait_for_function("() => document.getElementById('callBtnText').textContent === 'End Call'")
        page.fill("#textMessageInput", "What courses does MRU offer?")
        page.click("#sendTextBtn")
        page.wait_for_function(
            "() => document.getElementById('aiTranscript').textContent.includes('School of Engineering')"
        )
        page.click("#callBtn")
        page.wait_for_function(
            "() => document.getElementById('statusText').textContent === 'Agent is offline'"
        )

        # Check 2 & 3: End call while AI is generating & immediately start a second call
        page.evaluate(
            """
            () => {
                const origFetch = window.fetch.bind(window);
                window.__abortTest = { abortedCount: 0, callNum: 0 };
                window.fetch = (url, options = {}) => {
                    if (typeof url === 'string' && url.includes('/api/chat')) {
                        window.__abortTest.callNum += 1;
                        const num = window.__abortTest.callNum;
                        if (num === 1) {
                            return new Promise((resolve, reject) => {
                                if (options.signal) {
                                    options.signal.addEventListener('abort', () => {
                                        window.__abortTest.abortedCount += 1;
                                        reject(new DOMException('Aborted', 'AbortError'));
                                    });
                                }
                                setTimeout(() => {
                                    resolve(new Response(
                                        JSON.stringify({ reply: 'STALE_CALL_1_RESPONSE', session_id: 's1', model: 'gemini-4-hydrogen' }),
                                        { status: 200, headers: { 'Content-Type': 'application/json' } }
                                    ));
                                }, 2000);
                            });
                        }
                        if (num === 2) {
                            return Promise.resolve(new Response(
                                JSON.stringify({ reply: 'FRESH_CALL_2_RESPONSE', session_id: 's2', model: 'gemini-4-hydrogen' }),
                                { status: 200, headers: { 'Content-Type': 'application/json' } }
                            ));
                        }
                    }
                    return origFetch(url, options);
                };
            }
            """
        )

        page.click("#callBtn")
        page.fill("#textMessageInput", "Old question from call 1")
        page.click("#sendTextBtn")
        page.wait_for_function("() => document.getElementById('statusText').textContent === 'Thinking...'")
        # End call mid-flight, then immediately start a new call
        page.click("#callBtn")
        page.click("#callBtn")
        page.fill("#textMessageInput", "Fresh question in call 2")
        page.click("#sendTextBtn")
        page.wait_for_function(
            "() => document.getElementById('aiTranscript').textContent.includes('FRESH_CALL_2_RESPONSE')"
        )
        page.wait_for_timeout(400)
        assert page.evaluate("() => window.__abortTest.abortedCount") == 1
        assert "STALE_CALL_1_RESPONSE" not in page.locator("#aiTranscript").inner_text()
        spoken = page.evaluate("() => window.__speechMock.spokenTexts")
        assert all("STALE_CALL_1_RESPONSE" not in s for s in spoken)

        # Check 4: Invalid credentials / upstream error handled cleanly
        page.route(
            "**/api/chat",
            lambda route: route.fulfill(
                status=502,
                content_type="application/json",
                body=json.dumps({"detail": "Upstream Gemini API credentials were rejected."}),
            ),
        )
        page.fill("#textMessageInput", "Test error")
        page.click("#sendTextBtn")
        page.wait_for_function(
            "() => document.getElementById('statusBanner').textContent.includes('credentials were rejected')"
        )
        page.unroute("**/api/chat")

        # Check 6: Offline error handling
        context.set_offline(True)
        page.fill("#textMessageInput", "Offline question")
        page.click("#sendTextBtn")
        page.wait_for_function(
            "() => document.getElementById('statusBanner').textContent.toLowerCase().includes('offline')"
        )
        context.set_offline(False)
        page.evaluate("() => window.dispatchEvent(new Event('online'))")

        # Check 7: Long conversation bounds (max_history_turns=3 -> <=6 prior items sent)
        seen_history_lengths = []

        def inspect_history_route(route):
            payload = json.loads(route.request.post_data)
            seen_history_lengths.append(len(payload["history"]))
            route.continue_()

        page.route("**/api/chat", inspect_history_route)
        for idx in range(5):
            page.fill("#textMessageInput", f"Long turn {idx}")
            page.click("#sendTextBtn")
            page.wait_for_function("() => !document.getElementById('sendTextBtn').disabled")
        assert max(seen_history_lengths) <= 6
        page.unroute("**/api/chat")
        page.click("#callBtn")

        # Submit Enquiry & Book Counseling via UI
        page.click("#quickEnquiryBtn")
        page.wait_for_selector("#intakeModal.active")
        page.fill("#enqName", "Sana Fatima")
        page.fill("#enqPhone", "+91 9876543210")
        page.fill("#enqEmail", "sana@example.com")
        page.fill("#enqMessage", "Interested in CSE AI & ML")
        page.click("#submitEnquiryBtn")
        page.wait_for_function(
            "() => document.getElementById('intakeFeedback').textContent.includes('Enquiry submitted successfully')"
        )

        tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()
        page.click("#tabAppointment")
        page.fill("#apptName", "Sana Fatima")
        page.fill("#apptPhone", "+91 9876543210")
        page.fill("#apptEmail", "sana@example.com")
        page.fill("#apptDate", tomorrow)
        page.select_option("#apptTime", "02:00 PM")
        page.click("#submitAppointmentBtn")
        page.wait_for_function(
            "() => document.getElementById('intakeFeedback').textContent.includes('Counseling slot booked')"
        )
        page.click("#closeIntakeBtn")

        # Admin dashboard workflow
        page.goto(f"{live_server}/admin", wait_until="domcontentloaded")
        page.fill("#adminTokenInput", "e2e-admin-secret")
        page.click("#adminLoginForm button[type='submit']")
        page.wait_for_function("() => document.getElementById('statTotalEnquiries').textContent === '1'")
        assert "Sana Fatima" in page.locator("#tableContainer").inner_text()
        assert page.evaluate("() => localStorage.getItem('adminToken')") is None

        # Check 9: Desktop layout has no horizontal overflow
        overflow_desktop = page.evaluate(
            "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
        )
        assert overflow_desktop is False
        context.close()

        # Check 5 & 9: Mobile viewport (375x667) + denied microphone stops retries immediately
        mobile_ctx = browser.new_context(viewport={"width": 375, "height": 667})
        mobile_ctx.add_init_script(_mock_speech_init_script(deny_mic=True))
        mobile_page = mobile_ctx.new_page()
        mobile_page.goto(live_server, wait_until="domcontentloaded")

        mobile_overflow = mobile_page.evaluate(
            "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
        )
        assert mobile_overflow is False

        mobile_page.click("#callBtn")
        mobile_page.wait_for_function(
            "() => document.getElementById('statusBanner').textContent.includes('Microphone permission denied')"
        )
        mobile_page.wait_for_timeout(1200)
        # Permanent denial must stop after 1 attempt, never spinning an infinite retry loop
        assert mobile_page.evaluate("() => window.__speechMock.startCount") == 1
        mobile_ctx.close()

        browser.close()
