"""
UFC Matchup Analyzer — Streamlit Web App
Browse the upcoming UFC card or search any two fighters.
Scrapes ufcstats.com for stats, then uses Claude for a full matchup analysis.
"""

import os
import sys
import requests
import urllib.parse
import streamlit as st
from dotenv import load_dotenv

# ── Load API keys ─────────────────────────────────────────────────────────────
if "FIRECRAWL_API_KEY" in st.secrets:
    os.environ["FIRECRAWL_API_KEY"] = st.secrets["FIRECRAWL_API_KEY"]
    os.environ["ANTHROPIC_API_KEY"] = st.secrets["ANTHROPIC_API_KEY"]
else:
    load_dotenv()

# ── Imports ───────────────────────────────────────────────────────────────────
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "tools"))
from scrape_ufc_fighter import scrape_fighter
from scrape_ufc_card import scrape_upcoming_card
import anthropic

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="UFC Matchup Analyzer",
    page_icon="🥊",
    layout="centered",
)

st.title("🥊 UFC Matchup Analyzer")
st.caption("Pulls live stats from ufcstats.com · Analysis powered by Claude AI")
st.divider()

# ── Session state init ────────────────────────────────────────────────────────
if "do_analysis" not in st.session_state:
    st.session_state.do_analysis = False
if "f1" not in st.session_state:
    st.session_state.f1 = ""
if "f2" not in st.session_state:
    st.session_state.f2 = ""


# ── Helpers ───────────────────────────────────────────────────────────────────

@st.cache_data(ttl=3600)
def load_upcoming_card() -> dict:
    """Fetch next UFC event — cached for 1 hour to avoid repeated FireCrawl calls."""
    return scrape_upcoming_card()


def get_fighter_image(name: str) -> str | None:
    """
    Fetch a fighter's photo from Wikipedia's REST API.
    Returns a thumbnail URL or None if not found.
    """
    slug = urllib.parse.quote(name.replace(" ", "_"))
    try:
        r = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}",
            timeout=5,
            headers={"User-Agent": "UFC-Matchup-Analyzer/1.0"},
        )
        if r.status_code == 200:
            return r.json().get("thumbnail", {}).get("source")
    except Exception:
        pass
    return None


# ── Prompt helpers ────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are an expert UFC analyst with deep knowledge of mixed martial arts, fighter styles, and matchup dynamics. You analyze fighter statistics and fight histories to produce accurate, insightful matchup breakdowns.

When given two fighters' data:
1. Identify each fighter's true fighting style from their stats and history — not just their listed stance or reputation
2. Assess real strengths and weaknesses based on numbers, not hype
3. Identify how the styles interact — where each fighter has the edge and where they're vulnerable
4. Predict the most likely fight outcomes based on statistical probability and stylistic logic

Be specific and cite statistics. Avoid generic MMA commentary. If a stat shows "N/A", acknowledge the gap rather than inventing data."""


def format_fighter_block(f: dict) -> str:
    r  = f["record"]
    s  = f["striking"]
    g  = f["grappling"]
    wm = f["win_methods"]
    wm_note = wm.get("note", "")

    history_lines = []
    for fight in f["fight_history"]:
        line = f"  {fight['result']} vs {fight['opponent']} — {fight['method']}"
        if fight.get("round") and fight["round"] != "N/A":
            line += f", R{fight['round']}"
        if fight.get("time") and fight["time"] != "N/A":
            line += f" ({fight['time']})"
        history_lines.append(line)

    history_text = (
        "\n".join(history_lines) if history_lines
        else "  (No fight history parsed)"
    )

    return f"""=== {f['name'].upper()} ===
Record: {r['wins']}-{r['losses']}-{r['draws']}
Height: {f['height']} | Weight: {f['weight']} | Reach: {f['reach']} | Stance: {f['stance']}

Striking (career averages):
  {s['slpm']} sig. strikes landed/min | {s['sapm']} absorbed/min
  {s['str_acc']} striking accuracy | {s['str_def']} strike defense

Grappling (career averages):
  {g['td_avg']} takedowns/15min | {g['td_acc']} TD accuracy | {g['td_def']} TD defense
  {g['sub_avg']} submission attempts/15min

Win methods {wm_note}: {wm['ko']} KO/TKO | {wm['sub']} Submissions | {wm['dec']} Decisions

Recent fight history (most recent first):
{history_text}"""


def build_prompt(f1: dict, f2: dict) -> str:
    return f"""{format_fighter_block(f1)}

{format_fighter_block(f2)}

---

Produce the following analysis in this exact format:

## {f1['name']} — Fighting Style & Profile
[3-4 paragraphs: how they actually fight, what their stats reveal about their style, their best weapons, tendencies under pressure, and notable patterns from fight history]

## {f2['name']} — Fighting Style & Profile
[same structure as above]

## Head-to-Head: Strengths & Weaknesses
[2-3 paragraphs analyzing how these styles interact. Where does each fighter have the edge? What are the critical exchanges that will decide this fight? Be specific about which stats matter most in this matchup.]

## 3 Most Likely Fight Endings (Ranked by Probability)

**#1 — [Specific description, e.g., "Jon Jones wins by TKO, Round 3"]**
Probability: [High / Medium / Low]
Why: [2-3 sentences of specific reasoning]

**#2 — [Specific description]**
Probability: [High / Medium / Low]
Why: [2-3 sentences of specific reasoning]

**#3 — [Specific description]**
Probability: [High / Medium / Low]
Why: [2-3 sentences of specific reasoning]"""


def stream_analysis(f1: dict, f2: dict):
    """Generator that yields Claude's analysis text chunk by chunk."""
    client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))
    prompt = build_prompt(f1, f2)
    with client.messages.stream(
        model="claude-sonnet-4-6",
        max_tokens=4096,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        for text in stream.text_stream:
            yield text


# ── Fighter stat card ─────────────────────────────────────────────────────────

def show_fighter_card(f: dict, image_url: str | None = None):
    r = f["record"]
    s = f["striking"]
    g = f["grappling"]

    if image_url:
        st.image(image_url, width=200)

    st.markdown(f"### {f['name']}")
    st.markdown(
        f"**Record:** {r['wins']}-{r['losses']}-{r['draws']} &nbsp;|&nbsp; "
        f"**Height:** {f['height']} &nbsp;|&nbsp; "
        f"**Weight:** {f['weight']} &nbsp;|&nbsp; "
        f"**Reach:** {f['reach']} &nbsp;|&nbsp; "
        f"**Stance:** {f['stance']}"
    )

    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Striking**")
        st.markdown(
            f"- Landed/min: **{s['slpm']}**\n"
            f"- Accuracy: **{s['str_acc']}**\n"
            f"- Absorbed/min: **{s['sapm']}**\n"
            f"- Defense: **{s['str_def']}**"
        )
    with c2:
        st.markdown("**Grappling**")
        st.markdown(
            f"- TD avg: **{g['td_avg']}**/15min\n"
            f"- TD accuracy: **{g['td_acc']}**\n"
            f"- TD defense: **{g['td_def']}**\n"
            f"- Sub avg: **{g['sub_avg']}**/15min"
        )

    with st.expander("Recent fight history"):
        for fight in f["fight_history"]:
            emoji = "✅" if fight["result"] == "WIN" else ("❌" if fight["result"] == "LOSS" else "⚪")
            round_time = ""
            if fight.get("round") and fight["round"] != "N/A":
                round_time = f" R{fight['round']}"
                if fight.get("time") and fight["time"] != "N/A":
                    round_time += f" ({fight['time']})"
            yt_query = urllib.parse.quote(f"{f['name']} vs {fight['opponent']} full fight")
            yt_url = f"https://www.youtube.com/results?search_query={yt_query}"
            st.markdown(
                f"{emoji} **{fight['opponent']}** — {fight['method']}{round_time} "
                f"&nbsp;[▶ Watch]({yt_url})"
            )


# ── Tabs: Upcoming Card / Manual Search ───────────────────────────────────────

tab1, tab2 = st.tabs(["🗓️ Upcoming Card", "🔍 Manual Search"])

with tab1:
    if not os.environ.get("FIRECRAWL_API_KEY"):
        st.warning("FIRECRAWL_API_KEY not configured — cannot load upcoming card.")
    else:
        with st.spinner("Loading upcoming fight card..."):
            try:
                card = load_upcoming_card()
            except Exception as e:
                st.error(f"Could not load upcoming card: {e}")
                card = None

        if card:
            st.subheader(f"🗓️ {card['event_name']}")
            st.caption(f"{card['date']} · {card['location']}")
            st.divider()

            if not card["fights"]:
                st.info("No fights found on the card yet. Check back closer to the event.")
            else:
                for i, fight in enumerate(card["fights"]):
                    c1, c2, c3, c4 = st.columns([4, 0.6, 4, 2])
                    with c1:
                        st.markdown(f"**{fight['fighter1']}**")
                    with c2:
                        st.markdown("vs")
                    with c3:
                        wc = fight["weight_class"] if fight["weight_class"] != "N/A" else ""
                        st.markdown(f"**{fight['fighter2']}**")
                        if wc:
                            st.caption(wc)
                    with c4:
                        if st.button("⚡ Analyze", key=f"card_fight_{i}", use_container_width=True):
                            st.session_state.f1 = fight["fighter1"]
                            st.session_state.f2 = fight["fighter2"]
                            st.session_state.do_analysis = True

with tab2:
    col1, col2 = st.columns(2)
    with col1:
        manual_f1 = st.text_input("Fighter 1", placeholder="e.g. Jon Jones")
    with col2:
        manual_f2 = st.text_input("Fighter 2", placeholder="e.g. Stipe Miocic")

    if st.button("⚡ Analyze Matchup", type="primary", use_container_width=True):
        if not manual_f1.strip() or not manual_f2.strip():
            st.error("Please enter both fighter names.")
        else:
            st.session_state.f1 = manual_f1.strip()
            st.session_state.f2 = manual_f2.strip()
            st.session_state.do_analysis = True

# ── Analysis (runs when triggered from either tab) ────────────────────────────

if st.session_state.do_analysis:
    st.session_state.do_analysis = False

    f1_name = st.session_state.f1
    f2_name = st.session_state.f2

    if not f1_name or not f2_name:
        st.error("Fighter names missing. Please select or enter both fighters.")
        st.stop()

    if not os.environ.get("FIRECRAWL_API_KEY"):
        st.error("FIRECRAWL_API_KEY not configured. Check your Streamlit secrets.")
        st.stop()

    if not os.environ.get("ANTHROPIC_API_KEY"):
        st.error("ANTHROPIC_API_KEY not configured. Check your Streamlit secrets.")
        st.stop()

    st.divider()

    f1_data = None
    f2_data = None

    with st.status("Fetching fighter data...", expanded=True) as status:
        try:
            st.write(f"Looking up **{f1_name}** on ufcstats.com...")
            f1_data = scrape_fighter(f1_name)
            st.write(f"✅ Found {f1_data['name']} ({f1_data['record']['wins']}-{f1_data['record']['losses']}-{f1_data['record']['draws']})")

            st.write(f"Looking up **{f2_name}** on ufcstats.com...")
            f2_data = scrape_fighter(f2_name)
            st.write(f"✅ Found {f2_data['name']} ({f2_data['record']['wins']}-{f2_data['record']['losses']}-{f2_data['record']['draws']})")

            st.write("Fetching fighter images...")
            f1_img = get_fighter_image(f1_data["name"])
            f2_img = get_fighter_image(f2_data["name"])

            status.update(label="Data fetched!", state="complete")
        except SystemExit:
            status.update(label="Fighter not found", state="error")
            st.error(
                "Could not find one of the fighters on ufcstats.com. "
                "Check the spelling and try the full name (e.g., 'Jon Jones' not 'Jones')."
            )
            st.stop()
        except Exception as e:
            status.update(label="Error fetching data", state="error")
            st.error(f"Error: {e}")
            st.stop()

    # Fighter stat cards
    st.divider()
    col1, col2 = st.columns(2)
    with col1:
        show_fighter_card(f1_data, image_url=f1_img)
    with col2:
        show_fighter_card(f2_data, image_url=f2_img)

    # Claude analysis
    st.divider()
    st.markdown("## ⚡ AI Analysis")
    try:
        st.write_stream(stream_analysis(f1_data, f2_data))
    except anthropic.AuthenticationError:
        st.error("Invalid Anthropic API key. Check your Streamlit secrets.")
    except Exception as e:
        st.error(f"Analysis error: {e}")
