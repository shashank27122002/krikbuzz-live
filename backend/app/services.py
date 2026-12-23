import random, asyncio
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from .models import Ball, Prediction, User

BATTERS = ["A. Sharma", "V. Kohli", "S. Iyer", "R. Pant", "H. Pandya"]
BOWLERS = ["J. Bumrah", "M. Siraj", "K. Yadav", "A. Patel"]

async def make_commentary(ball_data: dict) -> str:
    # Safe deterministic fallback. An optional provider can be added without delaying delivery fan-out.
    await asyncio.sleep(0)
    if ball_data["wicket"]: return f"WICKET! {ball_data['batter']} is dismissed. A huge moment in the innings."
    runs = ball_data["total_runs"]
    if runs == 0: return f"Dot ball from {ball_data['bowler']}; the pressure builds."
    if runs == 4: return f"FOUR! {ball_data['batter']} finds the boundary with a crisp stroke."
    if runs == 6: return f"SIX! {ball_data['batter']} launches it into the stands."
    return f"{runs} run{'s' if runs != 1 else ''} added; {ball_data['batter']} keeps the innings moving."

def bucket_for(runs: int) -> str:
    if runs <= 5: return "0-5"
    if runs <= 10: return "6-10"
    return "11+"

def score_completed_overs(db: Session, match_id: str, innings: int, over_number: int):
    balls = db.scalars(select(Ball).where(Ball.match_id == match_id, Ball.innings == innings, Ball.over_number == over_number)).all()
    if not balls or not any(b.legal for b in balls): return
    actual = bucket_for(sum(b.total_runs for b in balls))
    predictions = db.scalars(select(Prediction).where(Prediction.match_id == match_id, Prediction.innings == innings, Prediction.over_number == over_number, Prediction.scored == False)).all()
    order = ["0-5", "6-10", "11+"]
    for p in predictions:
        distance = abs(order.index(p.bucket) - order.index(actual))
        p.points = 10 if distance == 0 else (3 if distance == 1 else 0)
        p.scored = True
