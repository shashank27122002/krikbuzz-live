import asyncio, random, re, time
from contextlib import asynccontextmanager
from collections import defaultdict, deque
from fastapi import FastAPI, Depends, HTTPException, WebSocket, WebSocketDisconnect, Query, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select, func, desc
from sqlalchemy.orm import Session
from .database import Base, engine, SessionLocal, get_db
from .models import User, Match, Ball, Prediction, ChatMessage
from .schemas import SignupIn, LoginIn, PredictionIn, ChatIn, AskIn
from .security import hash_password, verify_password, create_token, current_user, admin_user, public_user
from .realtime import hub
from .services import BATTERS, BOWLERS, make_commentary, score_completed_overs, bucket_for
from .config import settings

chat_windows: dict[int, deque] = defaultdict(deque)

async def simulator_loop():
    while True:
        db = SessionLocal()
        try:
            match = db.get(Match, "demo")
            if not match:
                match = Match(id="demo", title="India vs Australia · Demo Match", team_a="India", team_b="Australia", status="LIVE", innings=1)
                db.add(match); db.commit()
            last = db.scalar(select(func.max(Ball.seq)).where(Ball.match_id == "demo")) or 0
            legal_count = db.scalar(select(func.count()).select_from(Ball).where(Ball.match_id == "demo", Ball.legal == True)) or 0
            over_number = legal_count // 6
            ball_number = legal_count % 6 + 1
            # Add a small variety of wides/no-balls; they do not advance the legal-ball counter.
            is_extra = random.random() < 0.055
            legal = not is_extra
            outcome = random.choices([0,1,2,3,4,6,99], weights=[30,22,12,3,19,9,5])[0]
            wicket = outcome == 99
            batter_runs = 0 if wicket else outcome
            extras = (1 if is_extra else 0)
            total = batter_runs + extras
            batter = random.choice(BATTERS)
            bowler = random.choice(BOWLERS)
            row = Ball(match_id="demo", seq=last+1, innings=1, over_number=over_number, ball_number=ball_number if legal else ball_number, batter=batter, bowler=bowler, runs_batter=batter_runs, extras=extras, total_runs=total, wicket=wicket, legal=legal, commentary="")
            db.add(row); db.commit(); db.refresh(row)
            data = {"type":"ball", "seq":row.seq, "matchId":"demo", "innings":row.innings, "over":row.over_number, "ball":row.ball_number, "batter":row.batter, "bowler":row.bowler, "runs":row.runs_batter, "extras":row.extras, "totalRuns":row.total_runs, "wicket":row.wicket, "legal":row.legal, "createdAt":row.created_at.isoformat() if row.created_at else None}
            # Delivery is published immediately; commentary is computed after and never holds up the feed.
            await hub.publish("demo", data)
            if legal and ball_number == 6:
                score_completed_overs(db, "demo", 1, over_number); db.commit()
            async def commentary_task(ball_id: int, payload: dict):
                line = await make_commentary(payload)
                d = SessionLocal()
                try:
                    b = d.get(Ball, ball_id)
                    if b: b.commentary = line; d.commit()
                finally: d.close()
                await hub.publish("demo", {"type":"commentary", "seq":payload["seq"], "text":line})
            asyncio.create_task(commentary_task(row.id, {**data, "wicket":row.wicket, "total_runs":row.total_runs}))
        except Exception:
            db.rollback()
        finally: db.close()
        await asyncio.sleep(max(0.25, settings.simulator_interval_seconds))

@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if not db.get(Match, "demo"):
            db.add(Match(id="demo", title="India vs Australia · Demo Match", team_a="India", team_b="Australia", status="LIVE", innings=1)); db.commit()
    finally: db.close()
    task = asyncio.create_task(simulator_loop())
    yield
    task.cancel()
    try: await task
    except asyncio.CancelledError: pass

app = FastAPI(title="Krikbuzz Live API", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

@app.get("/api/health")
def health(): return {"status":"ok"}

@app.post("/api/auth/signup")
def signup(body: SignupIn, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)): raise HTTPException(409, "Email already registered")
    user = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password), role="fan")
    db.add(user); db.commit(); db.refresh(user)
    return {"token":create_token(user), "user":public_user(user)}

@app.post("/api/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash): raise HTTPException(401, "Invalid email or password")
    return {"token":create_token(user), "user":public_user(user)}

@app.get("/api/matches")
def matches(db: Session = Depends(get_db)):
    rows = db.scalars(select(Match).order_by(Match.created_at.desc())).all()
    return [{"id":m.id,"title":m.title,"teamA":m.team_a,"teamB":m.team_b,"status":m.status} for m in rows]

def scoreboard(db: Session, match_id: str):
    balls = db.scalars(select(Ball).where(Ball.match_id==match_id, Ball.innings==1).order_by(Ball.seq)).all()
    runs=sum(b.total_runs for b in balls); wickets=sum(1 for b in balls if b.wicket); legal=sum(1 for b in balls if b.legal)
    overs=f"{legal//6}.{legal%6}"
    rr=round(runs/(legal/6),2) if legal else 0.0
    return {"runs":runs,"wickets":wickets,"overs":overs,"legalBalls":legal,"runRate":rr}

@app.get("/api/matches/{match_id}/score")
def get_score(match_id: str, db: Session = Depends(get_db)):
    if not db.get(Match, match_id): raise HTTPException(404,"Match not found")
    return scoreboard(db, match_id)

@app.get("/api/matches/{match_id}/balls")
def get_balls(match_id: str, since: int = Query(0, ge=0), limit: int = Query(500, ge=1, le=2000), db: Session = Depends(get_db)):
    if not db.get(Match, match_id): raise HTTPException(404,"Match not found")
    rows=db.scalars(select(Ball).where(Ball.match_id==match_id, Ball.seq>since).order_by(Ball.seq).limit(limit)).all()
    return {"balls":[{"seq":b.seq,"innings":b.innings,"over":b.over_number,"ball":b.ball_number,"batter":b.batter,"bowler":b.bowler,"runs":b.runs_batter,"extras":b.extras,"totalRuns":b.total_runs,"wicket":b.wicket,"legal":b.legal,"commentary":b.commentary,"createdAt":b.created_at.isoformat() if b.created_at else None} for b in rows]}

@app.websocket("/ws")
async def websocket_match(ws: WebSocket, matchId: str = "demo", since: int = 0):
    db=SessionLocal()
    try:
        if not db.get(Match, matchId): await ws.close(code=1008); return
        await hub.connect(matchId, ws)
        # Snapshot high-water mark, then replay through it in strict order before allowing live stream.
        high = db.scalar(select(func.max(Ball.seq)).where(Ball.match_id==matchId)) or 0
        cursor=max(0,since)
        while cursor < high:
            batch=db.scalars(select(Ball).where(Ball.match_id==matchId, Ball.seq>cursor, Ball.seq<=high).order_by(Ball.seq).limit(500)).all()
            if not batch: break
            for b in batch:
                await ws.send_json({"type":"ball","seq":b.seq,"matchId":matchId,"innings":b.innings,"over":b.over_number,"ball":b.ball_number,"batter":b.batter,"bowler":b.bowler,"runs":b.runs_batter,"extras":b.extras,"totalRuns":b.total_runs,"wicket":b.wicket,"legal":b.legal,"replay":True})
                cursor=b.seq
        # If new deliveries landed while replay was being sent, drain them before switching to live.
        while True:
            latest=db.scalar(select(func.max(Ball.seq)).where(Ball.match_id==matchId)) or cursor
            if latest <= cursor: break
            batch=db.scalars(select(Ball).where(Ball.match_id==matchId, Ball.seq>cursor, Ball.seq<=latest).order_by(Ball.seq).limit(500)).all()
            for b in batch:
                await ws.send_json({"type":"ball","seq":b.seq,"matchId":matchId,"innings":b.innings,"over":b.over_number,"ball":b.ball_number,"batter":b.batter,"bowler":b.bowler,"runs":b.runs_batter,"extras":b.extras,"totalRuns":b.total_runs,"wicket":b.wicket,"legal":b.legal,"replay":True}); cursor=b.seq
        while True: await ws.receive_text()
    except WebSocketDisconnect: pass
    except Exception: pass
    finally:
        await hub.disconnect(matchId, ws)
        db.close()

@app.post("/api/matches/{match_id}/predictions")
def create_prediction(match_id: str, body: PredictionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    match=db.get(Match,match_id)
    if not match: raise HTTPException(404,"Match not found")
    legal=db.scalar(select(func.count()).select_from(Ball).where(Ball.match_id==match_id, Ball.innings==body.innings, Ball.legal==True)) or 0
    current_over=legal//6
    if body.over != current_over: raise HTTPException(409,"Predictions are only open for the next over")
    balls_in_target = db.scalar(select(func.count()).select_from(Ball).where(Ball.match_id==match_id, Ball.innings==body.innings, Ball.over_number==body.over, Ball.legal==True)) or 0
    if balls_in_target > 0: raise HTTPException(409,"Prediction window is locked; this over has started")
    exists=db.scalar(select(Prediction).where(Prediction.match_id==match_id,Prediction.user_id==user.id,Prediction.innings==body.innings,Prediction.over_number==body.over))
    if exists: raise HTTPException(409,"You have already predicted this over")
    p=Prediction(match_id=match_id,user_id=user.id,innings=body.innings,over_number=body.over,bucket=body.bucket)
    db.add(p); db.commit()
    return {"id":p.id,"innings":p.innings,"over":p.over_number,"bucket":p.bucket,"points":p.points}

@app.get("/api/matches/{match_id}/leaderboard")
def leaderboard(match_id: str, db: Session=Depends(get_db)):
    if not db.get(Match,match_id): raise HTTPException(404,"Match not found")
    rows=db.execute(select(User.id,User.name,func.sum(Prediction.points).label("points"),func.count(Prediction.id).label("predictions")).join(Prediction,Prediction.user_id==User.id).where(Prediction.match_id==match_id).group_by(User.id,User.name).order_by(desc("points"),User.name)).all()
    return {"leaderboard":[{"userId":r.id,"name":r.name,"points":int(r.points or 0),"predictions":r.predictions} for r in rows]}

@app.post("/api/matches/{match_id}/chat")
async def send_chat(match_id: str, body: ChatIn, user: User=Depends(current_user), db: Session=Depends(get_db)):
    if not db.get(Match,match_id): raise HTTPException(404,"Match not found")
    now=time.monotonic(); q=chat_windows[user.id]
    while q and now-q[0]>10: q.popleft()
    if len(q)>=5: raise HTTPException(429,"Chat rate limit: 5 messages per 10 seconds")
    text=body.text.strip()
    if not text: raise HTTPException(422,"Message cannot be empty")
    # Baseline moderation; configure an LLM moderation provider for richer semantic checks.
    if re.search(r"\b(?:kill yourself|racial slur|n[i1]gg(?:er|a)|rape you)\b",text,re.I): raise HTTPException(422,"Message blocked by moderation")
    q.append(now)
    row=ChatMessage(match_id=match_id,user_id=user.id,user_name=user.name,text=text)
    db.add(row); db.commit(); db.refresh(row)
    payload={"type":"chat","id":row.id,"userId":user.id,"name":user.name,"text":row.text,"createdAt":row.created_at.isoformat() if row.created_at else None}
    await hub.publish(match_id,payload)
    return payload

@app.post("/api/matches/{match_id}/ask")
def ask_match(match_id: str, body: AskIn, user: User=Depends(current_user), db: Session=Depends(get_db)):
    if not db.get(Match,match_id): raise HTTPException(404,"Match not found")
    question=body.question.lower()
    if any(k in question for k in ["top scorer","most runs","highest scorer"]):
        rows=db.execute(select(Ball.batter,func.sum(Ball.runs_batter).label("runs")).where(Ball.match_id==match_id, Ball.innings==1).group_by(Ball.batter).order_by(desc("runs"))).all()
        if not rows or not rows[0].runs: return {"answer":"There are not enough recorded batting runs to answer that yet."}
        return {"answer":f"{rows[0].batter} is the top scorer with {int(rows[0].runs)} runs in the recorded demo data."}
    if any(k in question for k in ["total score","score","how many runs"]):
        s=scoreboard(db,match_id); return {"answer":f"The recorded score is {s['runs']}/{s['wickets']} in {s['overs']} overs. Run rate: {s['runRate']}."}
    if "wicket" in question:
        s=scoreboard(db,match_id); return {"answer":f"{s['wickets']} wickets have fallen in the recorded innings."}
    return {"answer":"I cannot answer that from the match data currently stored. Try asking about the score, wickets or top scorer."}

@app.post("/api/matches/{match_id}/simulate")
async def simulate(match_id: str, user: User=Depends(admin_user)):
    if match_id!="demo": raise HTTPException(404,"Only the demo match is available")
    # Admin can request one immediate delivery; the background loop continues independently.
    db=SessionLocal()
    try:
        last=db.scalar(select(func.max(Ball.seq)).where(Ball.match_id==match_id)) or 0
        legal_count=db.scalar(select(func.count()).select_from(Ball).where(Ball.match_id==match_id,Ball.legal==True)) or 0
        legal=True; runs=random.choice([0,1,1,2,3,4,6]); wicket=random.random()<0.04
        b=Ball(match_id=match_id,seq=last+1,innings=1,over_number=legal_count//6,ball_number=legal_count%6+1,batter=random.choice(BATTERS),bowler=random.choice(BOWLERS),runs_batter=0 if wicket else runs,total_runs=0 if wicket else runs,wicket=wicket,legal=legal,commentary="")
        db.add(b); db.commit(); db.refresh(b)
        payload={"type":"ball","seq":b.seq,"matchId":match_id,"innings":1,"over":b.over_number,"ball":b.ball_number,"batter":b.batter,"bowler":b.bowler,"runs":b.runs_batter,"extras":0,"totalRuns":b.total_runs,"wicket":b.wicket,"legal":True}
        await hub.publish(match_id,payload)
        return {"status":"simulated","seq":b.seq}
    finally: db.close()
