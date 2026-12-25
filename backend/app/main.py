
import asyncio
import random
import re
import time

from contextlib import asynccontextmanager
from collections import defaultdict, deque

from fastapi import (
    FastAPI, Depends, HTTPException, WebSocket,
    WebSocketDisconnect, Query
)
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select, func, desc, text, inspect
from sqlalchemy.orm import Session

from .database import Base, engine, SessionLocal, get_db
from .models import User, Match, Ball, Prediction, ChatMessage
from .schemas import SignupIn, LoginIn, PredictionIn, ChatIn, AskIn
from .security import (
    hash_password, verify_password, create_token,
    current_user, admin_user, public_user
)
from .realtime import hub
from .services import (
    BATTERS, BOWLERS, generate_delivery,
    make_commentary, score_completed_overs
)
from .config import settings


MAX_OVERS = 20
MAX_WICKETS = 10

chat_windows = defaultdict(deque)


def migrate_database():
    inspector = inspect(engine)

    if "balls" not in inspector.get_table_names():
        return

    columns = [
        column["name"]
        for column in inspector.get_columns("balls")
    ]

    if "extra_type" not in columns:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "ALTER TABLE balls "
                    "ADD COLUMN extra_type VARCHAR(16) DEFAULT 'none'"
                )
            )


def innings_score(db: Session, match_id: str, innings: int):
    balls = db.scalars(
        select(Ball).where(
            Ball.match_id == match_id,
            Ball.innings == innings
        ).order_by(Ball.seq)
    ).all()

    runs = sum(ball.total_runs for ball in balls)
    wickets = sum(1 for ball in balls if ball.wicket)
    legal = sum(1 for ball in balls if ball.legal)

    overs = f"{legal // 6}.{legal % 6}"
    run_rate = round(runs / (legal / 6), 2) if legal else 0.0

    return {
        "innings": innings,
        "runs": runs,
        "wickets": wickets,
        "overs": overs,
        "legalBalls": legal,
        "runRate": run_rate,
    }


def scoreboard(db: Session, match_id: str):
    match = db.get(Match, match_id)

    first = innings_score(db, match_id, 1)
    second = innings_score(db, match_id, 2)

    current = second if match and match.innings == 2 else first

    return {
        **current,
        "innings1": first,
        "innings2": second,
        "currentInnings": match.innings if match else 1,
        "status": match.status if match else "UNKNOWN",
    }


def innings_finished(score):
    return (
        score["legalBalls"] >= MAX_OVERS * 6
        or score["wickets"] >= MAX_WICKETS
    )


def determine_result(db: Session, match: Match):
    first = innings_score(db, match.id, 1)
    second = innings_score(db, match.id, 2)

    if second["runs"] > first["runs"]:
        return f"{match.team_b} won by {10 - second['wickets']} wickets."

    if second["runs"] == first["runs"]:
        return "Match tied."

    return f"{match.team_a} won by {first['runs'] - second['runs']} runs."


def batting_state(db: Session, match_id: str, innings: int):
    balls = db.scalars(
        select(Ball)
        .where(
            Ball.match_id == match_id,
            Ball.innings == innings
        )
        .order_by(Ball.seq)
    ).all()

    striker = BATTERS[0]
    non_striker = BATTERS[1]
    next_batter_index = 2
    wickets = 0
    legal_in_over = 0

    for ball in balls:
        if ball.total_runs % 2 == 1:
            striker, non_striker = non_striker, striker

        if ball.wicket:
            wickets += 1

            if next_batter_index < len(BATTERS):
                striker = BATTERS[next_batter_index]
                next_batter_index += 1

        if ball.legal:
            legal_in_over += 1

            if legal_in_over == 6:
                striker, non_striker = non_striker, striker
                legal_in_over = 0

    return striker, non_striker, wickets


async def publish_delivery(db: Session, match: Match):
    innings = match.innings

    score = innings_score(db, match.id, innings)

    if innings_finished(score):
        return

    legal_count = score["legalBalls"]
    over_number = legal_count // 6
    ball_number = legal_count % 6 + 1

    batter, non_striker, wickets = batting_state(
        db, match.id, innings
    )

    if wickets >= MAX_WICKETS:
        return

    delivery = generate_delivery()
    bowler = BOWLERS[over_number % len(BOWLERS)]

    last_seq = db.scalar(
        select(func.max(Ball.seq)).where(
            Ball.match_id == match.id
        )
    ) or 0

    row = Ball(
        match_id=match.id,
        seq=last_seq + 1,
        innings=innings,
        over_number=over_number,
        ball_number=ball_number,
        batter=batter,
        bowler=bowler,
        runs_batter=delivery["runs_batter"],
        extras=delivery["extras"],
        extra_type=delivery["extra_type"],
        total_runs=delivery["total_runs"],
        wicket=delivery["wicket"],
        legal=delivery["legal"],
        commentary="",
    )

    db.add(row)
    db.commit()
    db.refresh(row)

    data = {
        "type": "ball",
        "seq": row.seq,
        "matchId": match.id,
        "innings": row.innings,
        "over": row.over_number,
        "ball": row.ball_number,
        "batter": row.batter,
        "bowler": row.bowler,
        "runs": row.runs_batter,
        "extras": row.extras,
        "extraType": row.extra_type,
        "totalRuns": row.total_runs,
        "wicket": row.wicket,
        "legal": row.legal,
        "createdAt": (
            row.created_at.isoformat() if row.created_at else None
        ),
    }

    await hub.publish(match.id, data)

    if row.legal and row.ball_number == 6:
        score_completed_overs(
            db, match.id, innings, over_number
        )
        db.commit()

    async def commentary_task(ball_id, payload):
        line = await make_commentary(payload)

        session = SessionLocal()

        try:
            ball = session.get(Ball, ball_id)

            if ball:
                ball.commentary = line
                session.commit()
        finally:
            session.close()

        await hub.publish(
            match.id,
            {
                "type": "commentary",
                "seq": payload["seq"],
                "text": line,
            }
        )

    asyncio.create_task(
        commentary_task(
            row.id,
            {
                **data,
                "wicket": row.wicket,
                "total_runs": row.total_runs,
                "extra_type": row.extra_type,
            },
        )
    )

    updated = innings_score(db, match.id, innings)

    if innings == 1 and innings_finished(updated):
        match.innings = 2
        db.commit()

        await hub.publish(
            match.id,
            {
                "type": "innings",
                "innings": 2,
                "target": updated["runs"] + 1,
                "message": "First innings completed. Second innings begins.",
            },
        )

    elif innings == 2:
        first = innings_score(db, match.id, 1)

        if (
            updated["runs"] > first["runs"]
            or innings_finished(updated)
        ):
            match.status = "COMPLETED"
            db.commit()

            await hub.publish(
                match.id,
                {
                    "type": "match_end",
                    "result": determine_result(db, match),
                },
            )


async def simulator_loop():
    while True:
        db = SessionLocal()

        try:
            match = db.get(Match, "demo")

            if not match:
                match = Match(
                    id="demo",
                    title="India vs Australia · T20",
                    team_a="India",
                    team_b="Australia",
                    status="LIVE",
                    innings=1,
                )

                db.add(match)
                db.commit()

            if match.status == "LIVE":
                await publish_delivery(db, match)

        except Exception as error:
            print("Simulator error:", error)
            db.rollback()

        finally:
            db.close()

        await asyncio.sleep(
            max(1, settings.simulator_interval_seconds)
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    migrate_database()

    db = SessionLocal()

    try:
        match = db.get(Match, "demo")

        if not match:
            db.add(
                Match(
                    id="demo",
                    title="India vs Australia · T20",
                    team_a="India",
                    team_b="Australia",
                    status="LIVE",
                    innings=1,
                )
            )
            db.commit()
    finally:
        db.close()

    task = asyncio.create_task(simulator_loop())

    yield

    task.cancel()

    try:
        await task
    except asyncio.CancelledError:
        pass


app = FastAPI(
    title="Krikbuzz Live API",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "*",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/auth/signup")
def signup(body: SignupIn, db: Session = Depends(get_db)):
    email = body.email.lower()

    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "Email already registered")

    user = User(
        email=email,
        name=body.name.strip(),
        password_hash=hash_password(body.password),
        role="fan",
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    return {
        "token": create_token(user),
        "user": public_user(user),
    }


@app.post("/api/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(
        select(User).where(User.email == body.email.lower())
    )

    if not user or not verify_password(
        body.password, user.password_hash
    ):
        raise HTTPException(401, "Invalid email or password")

    return {
        "token": create_token(user),
        "user": public_user(user),
    }


@app.get("/api/matches")
def matches(db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Match).order_by(Match.created_at.desc())
    ).all()

    return [
        {
            "id": match.id,
            "title": match.title,
            "teamA": match.team_a,
            "teamB": match.team_b,
            "status": match.status,
            "innings": match.innings,
        }
        for match in rows
    ]


@app.get("/api/matches/{match_id}/score")
def get_score(match_id: str, db: Session = Depends(get_db)):
    if not db.get(Match, match_id):
        raise HTTPException(404, "Match not found")

    return scoreboard(db, match_id)


@app.get("/api/matches/{match_id}/balls")
def get_balls(
    match_id: str,
    since: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=2000),
    db: Session = Depends(get_db),
):
    if not db.get(Match, match_id):
        raise HTTPException(404, "Match not found")

    rows = db.scalars(
        select(Ball)
        .where(
            Ball.match_id == match_id,
            Ball.seq > since,
        )
        .order_by(Ball.seq)
        .limit(limit)
    ).all()

    return {
        "balls": [
            {
                "seq": ball.seq,
                "innings": ball.innings,
                "over": ball.over_number,
                "ball": ball.ball_number,
                "batter": ball.batter,
                "bowler": ball.bowler,
                "runs": ball.runs_batter,
                "extras": ball.extras,
                "extraType": ball.extra_type,
                "totalRuns": ball.total_runs,
                "wicket": ball.wicket,
                "legal": ball.legal,
                "commentary": ball.commentary,
                "createdAt": (
                    ball.created_at.isoformat()
                    if ball.created_at else None
                ),
            }
            for ball in rows
        ]
    }


@app.websocket("/ws")
async def websocket_match(
    ws: WebSocket,
    matchId: str = "demo",
    since: int = 0,
):
    db = SessionLocal()

    try:
        if not db.get(Match, matchId):
            await ws.close(code=1008)
            return

        await hub.connect(matchId, ws)

        high = db.scalar(
            select(func.max(Ball.seq)).where(
                Ball.match_id == matchId
            )
        ) or 0

        cursor = max(0, since)

        while cursor < high:
            batch = db.scalars(
                select(Ball)
                .where(
                    Ball.match_id == matchId,
                    Ball.seq > cursor,
                    Ball.seq <= high,
                )
                .order_by(Ball.seq)
                .limit(500)
            ).all()

            if not batch:
                break

            for ball in batch:
                await ws.send_json({
                    "type": "ball",
                    "seq": ball.seq,
                    "matchId": matchId,
                    "innings": ball.innings,
                    "over": ball.over_number,
                    "ball": ball.ball_number,
                    "batter": ball.batter,
                    "bowler": ball.bowler,
                    "runs": ball.runs_batter,
                    "extras": ball.extras,
                    "extraType": ball.extra_type,
                    "totalRuns": ball.total_runs,
                    "wicket": ball.wicket,
                    "legal": ball.legal,
                    "replay": True,
                })

                cursor = ball.seq

        while True:
            await ws.receive_text()

    except WebSocketDisconnect:
        pass
    except Exception as error:
        print("WebSocket error:", error)
    finally:
        await hub.disconnect(matchId, ws)
        db.close()


@app.post("/api/matches/{match_id}/predictions")
def create_prediction(
    match_id: str,
    body: PredictionIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    match = db.get(Match, match_id)

    if not match:
        raise HTTPException(404, "Match not found")

    if match.status != "LIVE":
        raise HTTPException(409, "Match is not live")

    legal = db.scalar(
        select(func.count())
        .select_from(Ball)
        .where(
            Ball.match_id == match_id,
            Ball.innings == body.innings,
            Ball.legal == True,
        )
    ) or 0

    current_over = legal // 6

    if body.over != current_over:
        raise HTTPException(
            409, "Predictions are only open for the next over"
        )

    balls_in_target = db.scalar(
        select(func.count())
        .select_from(Ball)
        .where(
            Ball.match_id == match_id,
            Ball.innings == body.innings,
            Ball.over_number == body.over,
            Ball.legal == True,
        )
    ) or 0

    if balls_in_target > 0:
        raise HTTPException(
            409, "Prediction window is locked; this over has started"
        )

    exists = db.scalar(
        select(Prediction).where(
            Prediction.match_id == match_id,
            Prediction.user_id == user.id,
            Prediction.innings == body.innings,
            Prediction.over_number == body.over,
        )
    )

    if exists:
        raise HTTPException(
            409, "You have already predicted this over"
        )

    prediction = Prediction(
        match_id=match_id,
        user_id=user.id,
        innings=body.innings,
        over_number=body.over,
        bucket=body.bucket,
    )

    db.add(prediction)
    db.commit()
    db.refresh(prediction)

    return {
        "id": prediction.id,
        "innings": prediction.innings,
        "over": prediction.over_number,
        "bucket": prediction.bucket,
        "points": prediction.points,
    }


@app.get("/api/matches/{match_id}/leaderboard")
def leaderboard(
    match_id: str,
    db: Session = Depends(get_db),
):
    if not db.get(Match, match_id):
        raise HTTPException(404, "Match not found")

    rows = db.execute(
        select(
            User.id,
            User.name,
            func.sum(Prediction.points).label("points"),
            func.count(Prediction.id).label("predictions"),
        )
        .join(Prediction, Prediction.user_id == User.id)
        .where(Prediction.match_id == match_id)
        .group_by(User.id, User.name)
        .order_by(desc("points"), User.name)
    ).all()

    return {
        "leaderboard": [
            {
                "userId": row.id,
                "name": row.name,
                "points": int(row.points or 0),
                "predictions": row.predictions,
            }
            for row in rows
        ]
    }


@app.post("/api/matches/{match_id}/chat")
async def send_chat(
    match_id: str,
    body: ChatIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if not db.get(Match, match_id):
        raise HTTPException(404, "Match not found")

    now = time.monotonic()
    queue = chat_windows[user.id]

    while queue and now - queue[0] > 10:
        queue.popleft()

    if len(queue) >= 5:
        raise HTTPException(
            429, "Chat rate limit: 5 messages per 10 seconds"
        )

    message_text = body.text.strip()

    if not message_text:
        raise HTTPException(422, "Message cannot be empty")

    if re.search(
        r"\b(?:kill yourself|racial slur|n[i1]gg(?:er|a)|rape you)\b",
        message_text,
        re.I,
    ):
        raise HTTPException(422, "Message blocked by moderation")

    queue.append(now)

    row = ChatMessage(
        match_id=match_id,
        user_id=user.id,
        user_name=user.name,
        text=message_text,
    )

    db.add(row)
    db.commit()
    db.refresh(row)

    payload = {
        "type": "chat",
        "id": row.id,
        "userId": user.id,
        "name": user.name,
        "text": row.text,
        "createdAt": (
            row.created_at.isoformat()
            if row.created_at else None
        ),
    }

    await hub.publish(match_id, payload)

    return payload


@app.post("/api/matches/{match_id}/ask")
def ask_match(
    match_id: str,
    body: AskIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if not db.get(Match, match_id):
        raise HTTPException(404, "Match not found")

    question = body.question.lower()

    if any(
        keyword in question
        for keyword in ["top scorer", "most runs", "highest scorer"]
    ):
        rows = db.execute(
            select(
                Ball.batter,
                func.sum(Ball.runs_batter).label("runs"),
            )
            .where(
                Ball.match_id == match_id,
                Ball.innings == 1,
            )
            .group_by(Ball.batter)
            .order_by(desc("runs"))
        ).all()

        if not rows or not rows[0].runs:
            return {
                "answer": "There are not enough recorded batting runs to answer that yet."
            }

        return {
            "answer": (
                f"{rows[0].batter} is the top scorer with "
                f"{int(rows[0].runs)} runs in the recorded demo data."
            )
        }

    if any(
        keyword in question
        for keyword in ["total score", "score", "how many runs"]
    ):
        score = scoreboard(db, match_id)

        return {
            "answer": (
                f"The recorded score is "
                f"{score['runs']}/{score['wickets']} "
                f"in {score['overs']} overs. "
                f"Run rate: {score['runRate']}."
            )
        }

    if "wicket" in question:
        score = scoreboard(db, match_id)

        return {
            "answer": (
                f"{score['wickets']} wickets have fallen "
                f"in the current innings."
            )
        }

    return {
        "answer": (
            "I cannot answer that from the match data currently stored. "
            "Try asking about the score, wickets or top scorer."
        )
    }


@app.post("/api/matches/{match_id}/simulate")
async def simulate(
    match_id: str,
    user: User = Depends(admin_user),
):
    if match_id != "demo":
        raise HTTPException(
            404, "Only the demo match is available"
        )

    db = SessionLocal()

    try:
        match = db.get(Match, match_id)

        if not match or match.status != "LIVE":
            raise HTTPException(
                409, "Match is not available for simulation"
            )

        await publish_delivery(db, match)

        last = db.scalar(
            select(func.max(Ball.seq)).where(
                Ball.match_id == match_id
            )
        ) or 0

        return {
            "status": "simulated",
            "seq": last,
        }

    finally:
        db.close()
@app.post("/api/matches/{match_id}/restart")
def restart_match(
    match_id: str,
    user: User = Depends(admin_user),
):
    if match_id != "demo":
        raise HTTPException(404, "Only the demo match can be restarted")

    db = SessionLocal()

    try:
        match = db.get(Match, match_id)

        if not match:
            raise HTTPException(404, "Demo match not found")

        # Clear previous match data
        db.query(Prediction).filter(
            Prediction.match_id == match_id
        ).delete(synchronize_session=False)

        db.query(ChatMessage).filter(
            ChatMessage.match_id == match_id
        ).delete(synchronize_session=False)

        db.query(Ball).filter(
            Ball.match_id == match_id
        ).delete(synchronize_session=False)

        # Start a fresh match
        match.innings = 1
        match.status = "LIVE"

        db.commit()

        return {
            "status": "restarted",
            "matchId": match_id,
            "message": "Demo match restarted successfully"
        }

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()