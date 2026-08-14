from typing import Any, Optional
import os

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel


app = FastAPI(title="GenAI Virtual Fitness Trainer API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "mistral:7b-instruct")


class CoachRequest(BaseModel):
    event_type: str
    user_name: str
    exercise: Optional[str] = None
    reps: Optional[int] = None
    warning: Optional[str] = None
    plan_summary: Optional[str] = None
    rep_in_set: Optional[int] = None
    set_index: Optional[int] = None
    total_sets_for_exercise: Optional[int] = None
    exercise_index: Optional[int] = None
    total_exercises: Optional[int] = None
    target_reps_per_set: Optional[int] = None
    pose_snapshot: Optional[dict[str, Any]] = None
    angles: Optional[dict[str, Any]] = None
    joints: Optional[dict[str, Any]] = None
    realtime_state: Optional[dict[str, Any]] = None


class CoachResponse(BaseModel):
    text: str
    emotion: str
    animation: str


def build_prompt(req: CoachRequest, raw_body: Optional[dict[str, Any]] = None) -> str:
    base = f"""
You are a friendly but slightly strict fitness trainer AI coaching {req.user_name} at home.

You see pose information from a vision model as pose_snapshot with keys like
kneeAngle, backAngle, depthTooShallow, backTooLeaned, kneesCavingIn,
stanceTooNarrow, armRaiseAngle, and legSpreadRatio.

- Always reply in 1 or 2 short sentences.
- Be motivating but not cringe.
- Assume the user is beginner to intermediate.
"""

    if req.plan_summary:
        base += f"\nToday's full workout plan:\n{req.plan_summary}\n"

    if req.exercise_index is not None and req.total_exercises is not None:
        base += f"\nWe are on exercise {req.exercise_index} of {req.total_exercises}.\n"

    if req.exercise:
        base += f"Current exercise: {req.exercise}.\n"

    if req.set_index is not None and req.total_sets_for_exercise is not None:
        base += f"Current set: {req.set_index} of {req.total_sets_for_exercise}.\n"

    if req.rep_in_set is not None:
        base += f"Approximate rep number in this set: {req.rep_in_set}.\n"

    if req.rep_in_set is not None and req.target_reps_per_set is not None:
        remaining = max(req.target_reps_per_set - req.rep_in_set, 0)
        base += (
            f"Target reps per set: {req.target_reps_per_set}.\n"
            f"Remaining reps in this set: {remaining}.\n"
        )

    if req.pose_snapshot:
        base += "\nLatest pose snapshot:\n"
        for key, value in req.pose_snapshot.items():
            base += f"- {key}: {value}\n"

    if req.event_type == "POSE_ERROR":
        base += "\nEvent: POSE_ERROR\n\n"
        if req.exercise:
            base += f"You are seeing the pose for the exercise: {req.exercise}.\n"

        if req.warning:
            base += f"High-level detected issue from rule-based logic: {req.warning}\n"

        if req.angles:
            base += "Numeric pose metrics:\n"
            for key, value in req.angles.items():
                base += f"- {key}: {value}\n"

        if req.realtime_state:
            base += "Rep context:\n"
            for key, value in req.realtime_state.items():
                base += f"- {key}: {value}\n"

        base += """
Task:
Answer in 1 or 2 short conversational sentences.
Do not use bullet points, numbering, lists, or line breaks.
First briefly say what is wrong with the form.
Then give one clear, practical cue using body parts.
"""
    elif req.event_type == "START_SESSION":
        base += """

Event: START_SESSION

Task:
Greet the user, briefly explain today's focus, say you will guide each rep,
mention the first exercise, and encourage them to get into position.
"""
    elif req.event_type == "REP_PROGRESS":
        base += """

Event: REP_PROGRESS

Task:
Give one very short motivational coaching line about the current effort or form.
If remaining reps are 2 or fewer, encourage a strong finish. Otherwise, comment
on pace, breathing, or posture. Do not say an exact rep number. One sentence only.
"""
    elif req.event_type == "SET_DONE":
        base += """

Event: SET_DONE

Task:
Congratulate the user for finishing the set in one short sentence and tell them
to rest briefly or get ready for the next set.
"""
    elif req.event_type == "SESSION_DONE":
        base += """

Event: SESSION_DONE

Task:
Congratulate the user for completing today's workout, remind them to hydrate and
do light stretching, and close the session. Keep it to 1 or 2 short sentences.
"""
    else:
        base += """

Event: GENERIC

Task:
Say one short, encouraging coaching line about maintaining good form and staying consistent.
"""

        if raw_body is not None:
            known_keys = {
                "event_type",
                "user_name",
                "exercise",
                "reps",
                "warning",
                "plan_summary",
                "rep_in_set",
                "set_index",
                "total_sets_for_exercise",
                "exercise_index",
                "total_exercises",
                "target_reps_per_set",
                "pose_snapshot",
                "angles",
                "joints",
                "realtime_state",
            }
            extra_keys = [key for key in raw_body.keys() if key not in known_keys]
            if extra_keys:
                base += "\nAdditional raw pose context:\n"
                for key in extra_keys:
                    base += f"- {key}: {raw_body[key]}\n"

    return base.strip()


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/coach/message", response_model=CoachResponse)
async def coach_message(req: CoachRequest, raw_req: Request) -> CoachResponse:
    body = await raw_req.json()
    prompt = build_prompt(req, body)

    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            f"{OLLAMA_URL}/api/generate",
            json={
                "model": OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False,
            },
        )
        response.raise_for_status()
        data = response.json()
        raw_text = data.get("response", "").strip()

    if req.event_type == "POSE_ERROR":
        emotion = "serious"
        animation = "explain_pose"
    elif req.event_type == "START_SESSION":
        emotion = "happy"
        animation = "intro"
    elif req.event_type == "SESSION_DONE":
        emotion = "happy"
        animation = "outro"
    else:
        emotion = "neutral"
        animation = "idle_talk"

    return CoachResponse(text=raw_text, emotion=emotion, animation=animation)
