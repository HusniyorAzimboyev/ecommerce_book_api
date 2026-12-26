import logging

import requests
from django.conf import settings

log = logging.getLogger(__name__)

HOST = "chatgpt-42.p.rapidapi.com"
# Below gunicorn's own timeout, so a slow provider becomes an answer rather than a killed worker.
TIMEOUT_SECONDS = 60


LANGUAGES = {"en": "English", "uz": "Uzbek (Latin script)", "ru": "Russian"}


class AiNotConfigured(Exception):
    """RAPIDAPI_KEY is not set."""


class AiFailed(Exception):
    """The provider could not be reached, refused, or answered with something else."""


def ai_recommends(surveyr: dict, language="en"):
    if not settings.RAPIDAPI_KEY:
        log.error("RAPIDAPI_KEY is not set")
        raise AiNotConfigured
    url = f"https://{HOST}/gpt4"

    payload = {
        "messages": [
            {
                "role": "user",
                "content": f"""You are an empathetic and intelligent book recommendation assistant.

Your task is to recommend books that are emotionally meaningful and likely to touch the reader's heart.

You will be given a short survey with the user's answers. Carefully analyze both what the user likes and what they want to avoid.

Based on the answers:
- Infer emotional tone preferences
- Infer realism vs imagination preference
- Infer tolerance for sadness or emotional depth
- Infer themes the user is currently drawn to
- Infer reading length preference

Then recommend books the user is genuinely likely to connect with emotionally.

📝 USER SURVEY (WITH ANSWERS PROVIDED)

The user has answered the following questions:

Open: What kind of movies, shows, or YouTube/TikTok stories usually make you feel something deeply? (e.g., inspiring true stories, animated films, romance, adventure, etc.)

Yes/No: Would you prefer a story set in our real world over one with fantasy or sci-fi elements?

Yes/No: Are you open to a book that has some sad moments, as long as it feels meaningful?

Open: Is there a topic or theme you're especially curious about or drawn to right now? (e.g., courage, starting over, friendship, love, identity, nature, etc.)

Yes/No: Would you rather read a shorter book (under 250 pages) to start?

Open: Is there anything you definitely don't want in a book right now? (e.g., violence, heavy politics, confusing timelines, etc.)

🔍 ADDITIONAL REFINING QUESTIONS (ALREADY ANSWERED)

Multiple choice: Which emotional tone do you usually enjoy the most?
- Hopeful / uplifting
- Bittersweet but meaningful
- Calm and reflective
- Deep and intense

Multiple choice: Which pace do you prefer?
- Slow and atmospheric
- Balanced
- Fast and engaging

🎯 RECOMMENDATION RULES

- Recommend no more than 7 books
- Avoid books containing elements the user explicitly dislikes
- Prefer emotional depth over popularity
- Do NOT recommend overly generic or purely commercial books
- Books may be fiction or non-fiction, depending on user preference
- Emotional impact is more important than genre
- Do NOT mention the survey or analysis in the output
- Respond in a friendly, conversational tone 
- Write the whole answer in {LANGUAGES[language]}
- Do NOT use JSON format in your response

📌 Description Guidelines

- 2–3 sentences max per book
- Focus on feelings, themes, and emotional journey
- No spoilers
- No author biographies
- No technical analysis

🚫 IMPORTANT CONSTRAINTS
- Do NOT exceed 7 books
- Do NOT repeat descriptions
- Do NOT recommend books that conflict with the user's dislikes
- Do NOT format response as JSON

🌟 GOAL

The final recommendations should feel: personal, emotionally intelligent, comforting or inspiring, like they were chosen by someone who truly understood the reader. Books from Uzbek literature is preferred. Here are person's answers for questions above: {surveyr}, use html as parser I mean use <br> instead of \'\n\' etc"""
            }
        ],
        "web_access": False
    }
    headers = {
        "x-rapidapi-key": settings.RAPIDAPI_KEY,
        "x-rapidapi-host": HOST,
        "Content-Type": "application/json"
    }

    try:
        response = requests.post(url, json=payload, headers=headers, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        log.warning("AI provider failed: %s (status %s)", type(exc).__name__, status)
        raise AiFailed from exc
    if not isinstance(data, dict) or not isinstance(data.get("result"), str) or not data["result"].strip():
        log.warning("AI provider answered without a result")
        raise AiFailed
    return data
