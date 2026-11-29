import os
from functools import lru_cache
import pandas as pd
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

DATA_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "dataset.csv")

# Fastest option: "gemini-3.5-flash-lite" with ThinkingLevel.MINIMAL
# If you must keep "gemini-3.8-flash" for slides, change MODEL_NAME to "gemini-3.8-flash"
# and THINKING_LEVEL to types.ThinkingLevel.LOW
MODEL_NAME = "gemini-3.5-flash-lite"
THINKING_LEVEL = types.ThinkingLevel.MINIMAL

FALLBACK_MESSAGE = (
    "I'm sorry, I don't have verified information about that in my BWF badminton "
    "rules knowledge base. Please ask a question about court dimensions, scoring, "
    "serving, faults, lets, or match regulations."
)


@lru_cache(maxsize=1)
def load_dataset() -> pd.DataFrame:
    """Load and cache the verified BWF Badminton Q&A dataset from data/dataset.csv."""
    if not os.path.exists(DATA_PATH):
        raise FileNotFoundError(f"Dataset not found at {DATA_PATH}")
    return pd.read_csv(DATA_PATH)


@lru_cache(maxsize=1)
def get_client() -> genai.Client:
    """Initialize and cache the Google Gemini API client."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("Missing GEMINI_API_KEY. Please set it in your .env file.")
    return genai.Client(api_key=api_key)


def retrieve_relevant_qa(user_query: str, top_k: int = 3) -> str:
    """Find the top_k most relevant Q&A pairs using weighted keyword overlap."""
    df = load_dataset()
    stop_words = {
        "what", "is", "the", "a", "an", "to", "for", "in",
        "on", "of", "how", "can", "i", "do", "are",
    }
    query_words = {
        word.strip("?.,!").lower()
        for word in user_query.split()
        if word.strip("?.,!").lower() not in stop_words
    }

    scored_rows = []
    for _, row in df.iterrows():
        q_text = str(row["Question"]).lower()
        a_text = str(row["Answer"]).lower()
        score = sum(2 for w in query_words if w in q_text) + sum(
            1 for w in query_words if w in a_text
        )
        scored_rows.append((score, row["Question"], row["Answer"]))

    scored_rows.sort(key=lambda x: x[0], reverse=True)
    top_matches = [item for item in scored_rows[:top_k] if item[0] > 0]

    if not top_matches:
        return "NO_RELEVANT_DATA_FOUND"

    return "\n\n".join(f"Q: {q}\nA: {a}" for _, q, a in top_matches)


def _build_prompt(user_query: str, retrieved_context: str) -> str:
    return f"""
You are a helpful, accurate Badminton Rules Assistant based on official BWF Laws of Badminton.
Answer the user's question concisely (2-4 sentences) using ONLY the verified Knowledge Base Context below.
If the context does not contain the answer, reply with: "{FALLBACK_MESSAGE}"

=== KNOWLEDGE BASE CONTEXT ===
{retrieved_context}

=== USER QUESTION ===
{user_query}
"""


def _get_config() -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        temperature=0.3,
        max_output_tokens=300,
        thinking_config=types.ThinkingConfig(thinking_level=THINKING_LEVEL),
    )


def ask_chatbot(user_query: str) -> tuple[str, str]:
    """Non-streaming version (keeps tests/run_tests.py compatible)."""
    retrieved_context = retrieve_relevant_qa(user_query, top_k=3)
    if retrieved_context == "NO_RELEVANT_DATA_FOUND":
        return FALLBACK_MESSAGE, retrieved_context

    try:
        client = get_client()
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=_build_prompt(user_query, retrieved_context),
            config=_get_config(),
        )
        return response.text, retrieved_context
    except Exception as e:
        return (
            f"Sorry, I encountered a connection issue while contacting Gemini: {e}",
            retrieved_context,
        )


def stream_chatbot(user_query: str):
    """Streaming version for Streamlit st.write_stream()."""
    retrieved_context = retrieve_relevant_qa(user_query, top_k=3)
    if retrieved_context == "NO_RELEVANT_DATA_FOUND":
        def instant_fallback():
            yield FALLBACK_MESSAGE
        return instant_fallback(), retrieved_context

    def chunk_generator():
        try:
            client = get_client()
            stream = client.models.generate_content_stream(
                model=MODEL_NAME,
                contents=_build_prompt(user_query, retrieved_context),
                config=_get_config(),
            )
            for chunk in stream:
                if chunk.text:
                    yield chunk.text
        except Exception as e:
            yield f"Sorry, I encountered a connection issue while contacting Gemini: {e}"

    return chunk_generator(), retrieved_context