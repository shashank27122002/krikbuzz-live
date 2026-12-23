
import asyncio
import random

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Ball, Prediction

BATTERS = [
    "Rohit Sharma",
    "Yashasvi Jaiswal",
    "Virat Kohli",
    "Suryakumar Yadav",
    "Rishabh Pant",
    "Hardik Pandya",
    "Ravindra Jadeja",
    "Axar Patel",
    "Jasprit Bumrah",
    "Mohammed Siraj",
    "Arshdeep Singh",
]

BOWLERS = [
    "Jasprit Bumrah",
    "Mohammed Siraj",
    "Kuldeep Yadav",
    "Ravindra Jadeja",
    "Arshdeep Singh",
]

MAX_OVERS = 20
MAX_WICKETS = 10


def bucket_for(runs: int) -> str:
    if runs <= 5:
        return "0-5"
    if runs <= 10:
        return "6-10"
    return "11+"


def generate_delivery():
    """Generate one realistic cricket delivery."""

    outcomes = [
        ("normal", 0, 0, True, False),
        ("normal", 1, 0, True, False),
        ("normal", 2, 0, True, False),
        ("normal", 3, 0, True, False),
        ("normal", 4, 0, True, False),
        ("normal", 6, 0, True, False),
        ("normal", 0, 0, True, True),
        ("wide", 0, 1, False, False),
        ("no_ball", 0, 1, False, False),
        ("bye", 0, 1, True, False),
        ("leg_bye", 0, 1, True, False),
    ]

    weights = [28, 25, 10, 2, 15, 7, 8, 2, 1, 1, 1]

    extra_type, batter_runs, extras, legal, wicket = random.choices(
        outcomes, weights=weights, k=1
    )[0]

    # Wickets can occur only on normal deliveries in this simulator.
    return {
        "runs_batter": batter_runs,
        "extras": extras,
        "extra_type": extra_type,
        "total_runs": batter_runs + extras,
        "legal": legal,
        "wicket": wicket,
    }


def make_commentary_sync(ball_data: dict) -> str:
    batter = ball_data["batter"]
    bowler = ball_data["bowler"]
    runs = ball_data["total_runs"]

    if ball_data["wicket"]:
        return f"WICKET! {batter} is dismissed by {bowler}!"

    if ball_data["extra_type"] == "wide":
        return f"Wide ball from {bowler}. Extra run to the batting side."

    if ball_data["extra_type"] == "no_ball":
        return f"No-ball from {bowler}. An extra run and a free hit follows."

    if ball_data["extra_type"] == "bye":
        return f"Bye! The batters collect {runs} extra run."

    if ball_data["extra_type"] == "leg_bye":
        return f"Leg-bye! The batting side collects {runs} extra run."

    if runs == 0:
        return f"Dot ball from {bowler}. Pressure builds."

    if runs == 4:
        return f"FOUR! Beautiful boundary from {batter}."

    if runs == 6:
        return f"SIX! {batter} launches it over the boundary."

    return f"{runs} run(s) added by {batter}."


async def make_commentary(ball_data: dict) -> str:
    await asyncio.sleep(0)
    return make_commentary_sync(ball_data)


def score_completed_overs(
    db: Session,
    match_id: str,
    innings: int,
    over_number: int,
):
    balls = db.scalars(
        select(Ball).where(
            Ball.match_id == match_id,
            Ball.innings == innings,
            Ball.over_number == over_number,
        )
    ).all()

    if not balls or not any(b.legal for b in balls):
        return

    actual = bucket_for(sum(b.total_runs for b in balls))

    predictions = db.scalars(
        select(Prediction).where(
            Prediction.match_id == match_id,
            Prediction.innings == innings,
            Prediction.over_number == over_number,
            Prediction.scored == False,
        )
    ).all()

    order = ["0-5", "6-10", "11+"]

    for prediction in predictions:
        distance = abs(
            order.index(prediction.bucket) - order.index(actual)
        )

        prediction.points = (
            10 if distance == 0 else
            3 if distance == 1 else
            0
        )

        prediction.scored = True
