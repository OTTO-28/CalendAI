"""CalendAI — Streamlit Chat Interface with SSE streaming."""

import streamlit as st
import httpx
import json

API_BASE = "http://localhost:8000"

st.set_page_config(
    page_title="CalendAI",
    page_icon=":calendar:",
    layout="wide",
)

# ── Dark Theme CSS ─────────────────────────────────────────────────────
st.markdown("""
<style>
    /* ── Global ─────────────────────────────────────────────── */
    .stApp { max-width: 1100px; margin: 0 auto; }
    .block-container { padding-top: 2rem; }

    /* ── Profile Card ───────────────────────────────────────── */
    .profile-card {
        display: flex; align-items: center; gap: 14px;
        padding: 16px; border-radius: 14px;
        background: rgba(255,255,255,0.04);
        border: 1px solid rgba(255,255,255,0.08);
        margin-bottom: 4px;
    }
    .profile-avatar {
        width: 44px; height: 44px; border-radius: 50%;
        background: linear-gradient(135deg, #6C63FF, #a855f7);
        display: flex; align-items: center; justify-content: center;
        color: #fff; font-weight: 700; font-size: 1em;
        flex-shrink: 0; letter-spacing: 0.5px;
    }
    .profile-info { min-width: 0; }
    .profile-name { font-weight: 600; font-size: 0.95em; color: #f0f0f5; }
    .profile-email { color: #8b8b9e; font-size: 0.78em; margin-top: 2px; }
    .profile-status {
        display: inline-flex; align-items: center; gap: 5px;
        font-size: 0.72em; margin-top: 5px; color: #8b8b9e;
    }
    .status-dot {
        width: 7px; height: 7px; border-radius: 50%;
        display: inline-block;
    }
    .dot-green { background: #34d399; box-shadow: 0 0 6px rgba(52,211,153,0.5); }
    .dot-red { background: #f87171; box-shadow: 0 0 6px rgba(248,113,113,0.4); }

    /* ── Sidebar Sections ───────────────────────────────────── */
    .sidebar-header {
        font-size: 0.7em; font-weight: 600; text-transform: uppercase;
        letter-spacing: 1.2px; color: #6C63FF; margin-bottom: 8px;
    }
    .mem-item {
        padding: 8px 10px; margin: 3px 0; border-radius: 8px;
        background: rgba(255,255,255,0.03);
        border: 1px solid rgba(255,255,255,0.05);
        font-size: 0.85em; color: #d0d0dd; line-height: 1.4;
    }
    .mem-item b { color: #f0f0f5; font-weight: 600; }
    .mem-label { color: #7a7a90; font-size: 0.85em; }
    .stat-row {
        display: flex; gap: 16px; padding: 8px 0;
    }
    .stat-item {
        display: flex; align-items: baseline; gap: 6px;
        font-size: 0.82em; color: #8b8b9e;
    }
    .stat-val { font-size: 1.3em; font-weight: 700; color: #f0f0f5; }

    /* ── Trace Steps ────────────────────────────────────────── */
    .trace-step {
        border-radius: 10px; padding: 12px 16px; margin: 6px 0;
        font-size: 0.84em;
        background: rgba(108,99,255,0.06);
        border: 1px solid rgba(108,99,255,0.12);
        border-left: 3px solid #6C63FF;
    }
    .trace-step.error {
        border-left-color: #f87171;
        background: rgba(248,113,113,0.06);
        border-color: rgba(248,113,113,0.12);
    }
    .trace-step.blocked {
        border-left-color: #fbbf24;
        background: rgba(251,191,36,0.06);
        border-color: rgba(251,191,36,0.12);
    }
    .trace-tool { color: #a78bfa; font-weight: 600; }
    .trace-desc { color: #a0a0b5; margin-top: 4px; line-height: 1.4; }
    .trace-result { color: #34d399; margin-top: 3px; font-size: 0.95em; }
    .trace-time { color: #5a5a70; font-size: 0.85em; float: right; }
    .trace-err-msg { color: #f87171; margin-top: 3px; }
    .trace-blocked-msg { color: #fbbf24; margin-top: 3px; }

    /* ── Thinking Animation ─────────────────────────────────── */
    @keyframes glow-pulse {
        0%, 100% { opacity: 0.4; text-shadow: 0 0 8px rgba(108,99,255,0); }
        50% { opacity: 1; text-shadow: 0 0 12px rgba(108,99,255,0.3); }
    }
    .thinking-step {
        padding: 8px 14px; margin: 4px 0; border-radius: 8px;
        color: #a78bfa; font-size: 0.9em;
        background: rgba(108,99,255,0.05);
        animation: glow-pulse 1.8s ease-in-out infinite;
    }

    /* ── Welcome Page ───────────────────────────────────────── */
    .welcome-wrap {
        display: flex; flex-direction: column; align-items: center;
        justify-content: center; padding: 80px 20px 40px;
    }
    .welcome-title {
        font-size: 3em; font-weight: 800; letter-spacing: -1px;
        background: linear-gradient(135deg, #6C63FF 0%, #a855f7 50%, #ec4899 100%);
        -webkit-background-clip: text; -webkit-text-fill-color: transparent;
        background-clip: text; margin-bottom: 8px;
    }
    .welcome-sub {
        font-size: 1.15em; color: #8b8b9e; margin-bottom: 48px;
        text-align: center; max-width: 440px;
    }
    .features-grid {
        display: grid; grid-template-columns: 1fr 1fr; gap: 12px;
        max-width: 520px; width: 100%;
    }
    .feature-pill {
        display: flex; align-items: center; gap: 10px;
        padding: 14px 18px; border-radius: 12px;
        background: rgba(255,255,255,0.04);
        border: 1px solid rgba(255,255,255,0.07);
        font-size: 0.88em; color: #c0c0d0;
        transition: border-color 0.2s;
    }
    .feature-pill:hover { border-color: rgba(108,99,255,0.3); }
    .feature-icon { font-size: 1.3em; }
    .signin-wrap { margin-top: 40px; }
    .signin-link {
        display: inline-flex; align-items: center; gap: 8px;
        padding: 12px 32px; border-radius: 10px;
        background: linear-gradient(135deg, #6C63FF, #a855f7);
        color: white !important; font-weight: 600; font-size: 0.95em;
        text-decoration: none; transition: transform 0.15s, box-shadow 0.15s;
        box-shadow: 0 4px 20px rgba(108,99,255,0.3);
    }
    .signin-link:hover {
        transform: translateY(-1px);
        box-shadow: 0 6px 28px rgba(108,99,255,0.4);
    }
</style>
""", unsafe_allow_html=True)


# ── Session State Init ─────────────────────────────────────────────────

for key, default in {
    "messages": [],
    "conversation_id": None,
    "user_id": None,
    "user_info": None,
    "total_tool_rounds": 0,
    "total_messages": 0,
}.items():
    if key not in st.session_state:
        st.session_state[key] = default


# ── Helper Functions ───────────────────────────────────────────────────

def check_api_health() -> bool:
    try:
        return httpx.get(f"{API_BASE}/health", timeout=3).status_code == 200
    except Exception:
        return False


def get_authenticated_users() -> list[dict]:
    try:
        resp = httpx.get(f"{API_BASE}/auth/users", timeout=5)
        if resp.status_code == 200:
            return resp.json()
    except Exception:
        pass
    return []


def get_user_info(user_id: int) -> dict | None:
    try:
        resp = httpx.get(f"{API_BASE}/auth/me", params={"user_id": user_id}, timeout=5)
        if resp.status_code == 200:
            return resp.json()
    except Exception:
        pass
    return None


def get_rules(user_id: int) -> list:
    try:
        resp = httpx.get(f"{API_BASE}/calendar/rules", params={"user_id": user_id}, timeout=5)
        return resp.json() if resp.status_code == 200 else []
    except Exception:
        return []


def get_contacts(user_id: int) -> list:
    try:
        resp = httpx.get(f"{API_BASE}/calendar/contacts", params={"user_id": user_id}, timeout=5)
        return resp.json() if resp.status_code == 200 else []
    except Exception:
        return []


def get_preferences(user_id: int) -> dict:
    try:
        resp = httpx.get(f"{API_BASE}/calendar/preferences", params={"user_id": user_id}, timeout=5)
        return resp.json() if resp.status_code == 200 else {}
    except Exception:
        return {}


def get_initials(name: str) -> str:
    return "".join(word[0].upper() for word in name.split()[:2]) if name else "?"


def connect_user(user_id: int):
    info = get_user_info(user_id)
    if info:
        st.session_state.user_id = info["user_id"]
        st.session_state.user_info = info
        st.session_state.messages = []
        st.session_state.conversation_id = None
        st.session_state.total_tool_rounds = 0
        st.session_state.total_messages = 0


def parse_sse_events(raw_lines: list[str]):
    """Parse SSE text lines into event dicts."""
    current_event = None
    current_data = ""
    for line in raw_lines:
        line = line.rstrip("\n").rstrip("\r")
        if line.startswith("event: "):
            current_event = line[7:]
        elif line.startswith("data: "):
            current_data = line[6:]
        elif line == "" and current_event:
            try:
                data = json.loads(current_data)
            except (json.JSONDecodeError, ValueError):
                data = {"raw": current_data}
            yield {"event": current_event, "data": data}
            current_event = None
            current_data = ""


def stream_message(user_id: int, message: str, conversation_id: int | None = None):
    """Send message and stream SSE response. Yields event dicts."""
    payload = {"user_id": user_id, "message": message}
    if conversation_id:
        payload["conversation_id"] = conversation_id

    with httpx.Client(timeout=120) as client:
        with client.stream("POST", f"{API_BASE}/chat/stream", json=payload) as resp:
            resp.raise_for_status()
            buffer = ""
            for chunk in resp.iter_text():
                buffer += chunk
                # Split on double newlines (SSE delimiter)
                while "\n\n" in buffer:
                    event_text, buffer = buffer.split("\n\n", 1)
                    lines = event_text.strip().split("\n")
                    for evt in parse_sse_events(lines + [""]):
                        yield evt


def render_traces(traces: list):
    """Render paired tool_call + tool_result as step cards."""
    if not traces:
        return
    i = 0
    while i < len(traces):
        trace = traces[i]
        action = trace.get("action", "")
        if not action.startswith("tool_call:") and action not in ("rule_violation", "pending_confirmation", "risk_check"):
            i += 1
            continue

        if action == "risk_check":
            risk = trace.get("input_summary", "")
            st.markdown(
                f'<div class="trace-step"><span class="trace-tool">Risk Assessment</span>'
                f'<div class="trace-desc">{trace.get("reasoning", "")}</div></div>',
                unsafe_allow_html=True,
            )
            i += 1
            continue

        if action == "rule_violation":
            st.markdown(
                f'<div class="trace-step blocked"><span class="trace-tool">Rule Violation</span>'
                f'<div class="trace-blocked-msg">{trace.get("reasoning", "")}</div></div>',
                unsafe_allow_html=True,
            )
            i += 1
            continue

        if action == "pending_confirmation":
            st.markdown(
                f'<div class="trace-step blocked"><span class="trace-tool">Awaiting Confirmation</span>'
                f'<div class="trace-blocked-msg">{trace.get("reasoning", "")}</div></div>',
                unsafe_allow_html=True,
            )
            i += 1
            continue

        tool_name = action.replace("tool_call:", "")
        reasoning = trace.get("reasoning", f"Called {tool_name}")
        duration = trace.get("duration_ms", 0)

        result_trace = None
        if i + 1 < len(traces) and traces[i + 1].get("action") == f"tool_result:{tool_name}":
            result_trace = traces[i + 1]
            i += 1

        error = trace.get("error") or (result_trace.get("error") if result_trace else None)
        result_reasoning = result_trace.get("reasoning", "") if result_trace else ""
        is_blocked = "BLOCKED" in result_reasoning if result_reasoning else False

        if error:
            css_class = "trace-step error"
        elif is_blocked:
            css_class = "trace-step blocked"
        else:
            css_class = "trace-step"

        html = f'<div class="{css_class}">'
        html += f'<span class="trace-time">{duration}ms</span>'
        html += f'<span class="trace-tool">{tool_name}</span>'
        html += f'<div class="trace-desc">{reasoning}</div>'
        if error:
            html += f'<div class="trace-err-msg">{error}</div>'
        elif is_blocked:
            html += f'<div class="trace-blocked-msg">{result_reasoning}</div>'
        elif result_reasoning:
            html += f'<div class="trace-result">{result_reasoning}</div>'
        html += '</div>'
        st.markdown(html, unsafe_allow_html=True)
        i += 1


# ── Sidebar ────────────────────────────────────────────────────────────

with st.sidebar:
    st.markdown('<div class="sidebar-header">CalendAI</div>', unsafe_allow_html=True)
    st.caption("AI Executive Assistant")

    if not check_api_health():
        st.error("API offline. Run: `uvicorn main:app --reload`")
        st.stop()

    st.divider()

    if not st.session_state.user_id:
        users = get_authenticated_users()
        if len(users) == 1:
            connect_user(users[0]["user_id"])
            st.rerun()
        elif len(users) > 1:
            st.markdown("**Select account**")
            for u in users:
                if st.button(f"{u['name']} ({u['email']})", key=f"u_{u['user_id']}", use_container_width=True):
                    connect_user(u["user_id"])
                    st.rerun()
        else:
            st.info("No accounts. [Sign in with Google](http://localhost:8000/auth/login)")
            st.stop()

    if st.session_state.user_info:
        info = st.session_state.user_info
        initials = get_initials(info.get("name", ""))
        dot_cls = "dot-green" if info.get("has_calendar") else "dot-red"
        status_txt = "Calendar synced" if info.get("has_calendar") else "Not connected"

        st.markdown(f'''
        <div class="profile-card">
            <div class="profile-avatar">{initials}</div>
            <div class="profile-info">
                <div class="profile-name">{info.get("name", "User")}</div>
                <div class="profile-email">{info.get("email", "")}</div>
                <div class="profile-status">
                    <span class="status-dot {dot_cls}"></span> {status_txt}
                </div>
            </div>
        </div>
        ''', unsafe_allow_html=True)

    st.divider()

    if st.session_state.user_id:
        if st.button("+ New Conversation", use_container_width=True):
            st.session_state.messages = []
            st.session_state.conversation_id = None
            st.session_state.total_tool_rounds = 0
            st.session_state.total_messages = 0
            st.rerun()

    # ── Memory ──
    if st.session_state.user_id:
        st.divider()
        st.markdown('<div class="sidebar-header">Memory</div>', unsafe_allow_html=True)

        rules = get_rules(st.session_state.user_id)
        with st.expander(f"Rules  ({len(rules)})", expanded=len(rules) > 0):
            if rules:
                for rule in rules:
                    st.markdown(f'<div class="mem-item">{rule["rule_text"]}</div>', unsafe_allow_html=True)
            else:
                st.caption("No rules yet.")

        contacts = get_contacts(st.session_state.user_id)
        with st.expander(f"Contacts  ({len(contacts)})", expanded=False):
            if contacts:
                for c in contacts:
                    rel = f' <span class="mem-label">({c["relationship"]})</span>' if c.get("relationship") else ""
                    st.markdown(f'<div class="mem-item"><b>{c["name"]}</b> &mdash; {c["email"]}{rel}</div>', unsafe_allow_html=True)
            else:
                st.caption("No contacts yet.")

        prefs = get_preferences(st.session_state.user_id)
        with st.expander(f"Preferences  ({len(prefs)})", expanded=False):
            if prefs:
                for key, value in prefs.items():
                    st.markdown(f'<div class="mem-item"><span class="mem-label">{key}:</span> {value}</div>', unsafe_allow_html=True)
            else:
                st.caption("No preferences yet.")

        st.divider()
        st.markdown(f'''
        <div class="stat-row">
            <div class="stat-item"><span class="stat-val">{st.session_state.total_messages}</span> messages</div>
            <div class="stat-item"><span class="stat-val">{st.session_state.total_tool_rounds}</span> tool calls</div>
        </div>
        ''', unsafe_allow_html=True)


# ── Main Chat Area ─────────────────────────────────────────────────────

if not st.session_state.user_id:
    st.markdown('''
    <div class="welcome-wrap">
        <div class="welcome-title">CalendAI</div>
        <div class="welcome-sub">
            Your AI executive assistant that understands your time,
            enforces your rules, and manages your calendar.
        </div>
        <div class="features-grid">
            <div class="feature-pill">
                <span class="feature-icon">&#128197;</span>
                <span>Smart scheduling</span>
            </div>
            <div class="feature-pill">
                <span class="feature-icon">&#129504;</span>
                <span>Persistent memory</span>
            </div>
            <div class="feature-pill">
                <span class="feature-icon">&#128101;</span>
                <span>Contact resolution</span>
            </div>
            <div class="feature-pill">
                <span class="feature-icon">&#128270;</span>
                <span>Full observability</span>
            </div>
            <div class="feature-pill">
                <span class="feature-icon">&#128737;</span>
                <span>Rule enforcement</span>
            </div>
            <div class="feature-pill">
                <span class="feature-icon">&#9888;&#65039;</span>
                <span>Risk-aware actions</span>
            </div>
        </div>
        <div class="signin-wrap">
            <a href="http://localhost:8000/auth/login" class="signin-link">
                Sign in with Google
            </a>
        </div>
    </div>
    ''', unsafe_allow_html=True)
    st.stop()

# Display chat history
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg["role"] == "assistant" and msg.get("traces"):
            tool_traces = [t for t in msg["traces"] if t.get("action", "").startswith(("tool_call:", "risk_check", "rule_violation", "pending_confirmation"))]
            if tool_traces:
                with st.expander(
                    f"Agent Trace \u2014 {msg.get('tool_rounds', 0)} rounds, {msg.get('duration_ms', 0)}ms",
                    expanded=False,
                ):
                    render_traces(msg["traces"])

# Chat input
if prompt := st.chat_input("Message CalendAI..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        # Streaming response
        thinking_ph = st.empty()
        thinking_ph.markdown('<div class="thinking-step">Thinking...</div>', unsafe_allow_html=True)

        response_ph = st.empty()
        trace_container = st.container()

        try:
            full_text = ""
            all_traces = []
            tool_rounds = 0
            duration_ms = 0
            tool_steps_shown = []

            for event in stream_message(
                user_id=st.session_state.user_id,
                message=prompt,
                conversation_id=st.session_state.conversation_id,
            ):
                etype = event["event"]
                data = event["data"]

                if etype == "conversation_id":
                    st.session_state.conversation_id = data.get("conversation_id")

                elif etype == "thinking":
                    round_num = data.get("round", 1)
                    thinking_ph.markdown(
                        f'<div class="thinking-step">Reasoning (round {round_num})...</div>',
                        unsafe_allow_html=True,
                    )

                elif etype == "text_delta":
                    full_text += data.get("delta", "")
                    thinking_ph.empty()
                    response_ph.markdown(full_text + " \u258c")  # Blinking cursor effect

                elif etype == "tool_call":
                    desc = data.get("description", data.get("tool", ""))
                    thinking_ph.markdown(
                        f'<div class="thinking-step">{desc}</div>',
                        unsafe_allow_html=True,
                    )
                    tool_steps_shown.append(data)

                elif etype == "tool_result":
                    result_desc = data.get("result", "Done")
                    tool_name = data.get("tool", "")
                    thinking_ph.markdown(
                        f'<div class="thinking-step">{tool_name}: {result_desc}</div>',
                        unsafe_allow_html=True,
                    )

                elif etype == "error":
                    thinking_ph.empty()
                    st.error(f"Agent error: {data.get('message', 'Unknown error')}")

                elif etype == "done":
                    tool_rounds = data.get("tool_rounds", 0)
                    duration_ms = data.get("duration_ms", 0)
                    all_traces = data.get("traces", [])

            # Finalize display
            thinking_ph.empty()
            if full_text:
                response_ph.markdown(full_text)

            st.session_state.total_messages += 1
            st.session_state.total_tool_rounds += tool_rounds

            # Show trace expander
            if all_traces:
                tool_traces = [t for t in all_traces if t.get("action", "").startswith(("tool_call:", "risk_check", "rule_violation", "pending_confirmation"))]
                if tool_traces:
                    with trace_container:
                        with st.expander(
                            f"Agent Trace \u2014 {tool_rounds} rounds, {duration_ms}ms",
                            expanded=False,
                        ):
                            render_traces(all_traces)

            st.session_state.messages.append({
                "role": "assistant",
                "content": full_text,
                "traces": all_traces,
                "tool_rounds": tool_rounds,
                "duration_ms": duration_ms,
            })

        except httpx.HTTPStatusError as e:
            thinking_ph.empty()
            st.error(f"API error: {e.response.status_code} \u2014 {e.response.text}")
        except httpx.ConnectError:
            thinking_ph.empty()
            st.error("Cannot connect to API. Is the server running?")
        except Exception as e:
            thinking_ph.empty()
            st.error(f"Error: {str(e)}")

    st.rerun()
