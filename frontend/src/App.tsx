
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';

import {
  Activity,
  ArrowDown,
  ArrowUpRight,
  BrainCircuit,
  Check,
  ChevronRight,
  Flame,
  LogIn,
  MessageCircle,
  Radio,
  Send,
  ShieldCheck,
  Sparkles,
  Trophy,
  Wifi,
  WifiOff,
  Zap,
} from 'lucide-react';

import { apiBase, request } from './lib/api';

type Ball = {
  seq: number;
  innings: number;
  over: number;
  ball: number;
  batter: string;
  bowler: string;
  runs: number;
  extras: number;
  totalRuns: number;
  wicket: boolean;
  legal: boolean;
  commentary?: string;
  replay?: boolean;
};

type Chat = {
  id: number;
  userId: number;
  name: string;
  text: string;
  createdAt: string;
};

type InningsScore = {
  innings: number;
  runs: number;
  wickets: number;
  overs: string;
  legalBalls: number;
  runRate: number;
};

type Score = {
  runs: number;
  wickets: number;
  overs: string;
  legalBalls: number;
  runRate: number;
  innings1: InningsScore;
  innings2: InningsScore;
  currentInnings: number;
  status: string;
};

type Match = {
  id: string;
  title: string;
  teamA: string;
  teamB: string;
  status: string;
  innings?: number;
};

type User = {
  id: number;
  email: string;
  name: string;
  role: string;
};

const emptyInnings: InningsScore = {
  innings: 1,
  runs: 0,
  wickets: 0,
  overs: '0.0',
  legalBalls: 0,
  runRate: 0,
};

const initialScore: Score = {
  runs: 0,
  wickets: 0,
  overs: '0.0',
  legalBalls: 0,
  runRate: 0,
  innings1: { ...emptyInnings, innings: 1 },
  innings2: { ...emptyInnings, innings: 2 },
  currentInnings: 1,
  status: 'LIVE',
};

function App() {
  const [match, setMatch] = useState<Match | null>(null);
  const [score, setScore] = useState<Score>(initialScore);
  const [balls, setBalls] = useState<Ball[]>([]);
  const [commentary, setCommentary] = useState<Record<number, string>>({});

  const [connected, setConnected] = useState(false);
  const [user, setUser] = useState<User | null>(() => {
    try {
      return JSON.parse(localStorage.getItem('krikbuzz-user') || 'null');
    } catch {
      return null;
    }
  });

  const [leaderboard, setLeaderboard] = useState<any[]>([]);
  const [chat, setChat] = useState<Chat[]>([]);
  const [chatText, setChatText] = useState('');

  const [question, setQuestion] = useState('');
  const [answer, setAnswer] = useState('');

  const [authOpen, setAuthOpen] = useState(false);
  const [authMode, setAuthMode] = useState<'login' | 'signup'>('login');
  const [authName, setAuthName] = useState('');
  const [authEmail, setAuthEmail] = useState('');
  const [authPassword, setAuthPassword] = useState('');

  const [prediction, setPrediction] = useState('');
  const [toast, setToast] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const lastSeq = useRef(0);
  const chatEnd = useRef<HTMLDivElement>(null);
  const socketRef = useRef<WebSocket | null>(null);

  const notify = (message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(''), 3000);
  };

  const refreshScore = useCallback(async () => {
    try {
      const result = await request<Score>('/api/matches/demo/score');
      setScore(result);
    } catch {
      // Keep the last successfully loaded score.
    }
  }, []);

  const refreshLeaderboard = useCallback(async () => {
    try {
      const result = await request<{ leaderboard: any[] }>(
        '/api/matches/demo/leaderboard'
      );

      setLeaderboard(result.leaderboard);
    } catch {
      // Leaderboard is optional while the API is unavailable.
    }
  }, []);

  const refreshBalls = useCallback(async () => {
    try {
      const result = await request<{ balls: Ball[] }>(
        '/api/matches/demo/balls?since=0&limit=2000'
      );

      setBalls(result.balls.slice(-30));

      lastSeq.current = Math.max(
        lastSeq.current,
        ...result.balls.map((ball) => ball.seq),
        0
      );
    } catch {
      // Keep the existing feed.
    }
  }, []);

  useEffect(() => {
    let alive = true;

    async function initialise() {
      try {
        const matches = await request<Match[]>('/api/matches');

        if (!alive) return;

        const demoMatch = matches.find((item) => item.id === 'demo');
        setMatch(demoMatch || null);

        await Promise.all([
          refreshScore(),
          refreshBalls(),
          refreshLeaderboard(),
        ]);
      } catch (err) {
        if (alive) {
          setError(
            err instanceof Error ? err.message : 'API unavailable'
          );
        }
      } finally {
        if (alive) setLoading(false);
      }
    }

    initialise();

    return () => {
      alive = false;
    };
  }, [refreshScore, refreshBalls, refreshLeaderboard]);

  useEffect(() => {
    const wsUrl =
      apiBase.replace(/^http/, 'ws') +
      `/ws?matchId=demo&since=${lastSeq.current}`;

    const ws = new WebSocket(wsUrl);
    socketRef.current = ws;

    ws.onopen = () => setConnected(true);

    ws.onclose = () => setConnected(false);

    ws.onerror = () => setConnected(false);

    ws.onmessage = (event) => {
      try {
        const message = JSON.parse(event.data);

        if (message.type === 'ball') {
          const ball = message as Ball;

          if (ball.seq <= lastSeq.current) return;

          lastSeq.current = ball.seq;

          setBalls((previous) =>
            [...previous, ball].slice(-30)
          );

          // Fetch the authoritative backend score.
          refreshScore();

          if (ball.legal && ball.ball === 6) {
            refreshLeaderboard();
          }
        }

        if (message.type === 'commentary') {
          setCommentary((previous) => ({
            ...previous,
            [message.seq]: message.text,
          }));
        }

        if (message.type === 'chat') {
          setChat((previous) =>
            [...previous, message as Chat].slice(-80)
          );
        }

        if (
          message.type === 'innings' ||
          message.type === 'match_end'
        ) {
          refreshScore();
          refreshBalls();
        }
      } catch (err) {
        console.error('WebSocket message error:', err);
      }
    };

    return () => {
      ws.close();
      socketRef.current = null;
    };
  }, [refreshScore, refreshBalls, refreshLeaderboard]);

  useEffect(() => {
    chatEnd.current?.scrollIntoView({ behavior: 'smooth' });
  }, [chat]);

  const lastBall = balls[balls.length - 1];

  const recentOvers = useMemo(() => {
    const groups: Record<string, Ball[]> = {};

    for (const ball of balls) {
      const key = `${ball.innings}-${ball.over}`;

      (groups[key] ||= []).push(ball);
    }

    return Object.entries(groups).slice(-4).reverse();
  }, [balls]);

  const currentInnings = score.currentInnings || 1;
  const currentOver = Math.floor(score.legalBalls / 6);

  const firstInnings = score.innings1 || emptyInnings;
  const secondInnings = score.innings2 || {
    ...emptyInnings,
    innings: 2,
  };

  const target = firstInnings.runs + 1;
  const runsRequired = Math.max(0, target - secondInnings.runs);

  async function submitAuth(event: React.FormEvent) {
    event.preventDefault();

    try {
      const path =
        authMode === 'signup'
          ? '/api/auth/signup'
          : '/api/auth/login';

      const body =
        authMode === 'signup'
          ? {
              name: authName,
              email: authEmail,
              password: authPassword,
            }
          : {
              email: authEmail,
              password: authPassword,
            };

      const result = await request<{
        token: string;
        user: User;
      }>(path, {
        method: 'POST',
        body: JSON.stringify(body),
      });

      localStorage.setItem('krikbuzz-token', result.token);
      localStorage.setItem(
        'krikbuzz-user',
        JSON.stringify(result.user)
      );

      setUser(result.user);
      setAuthOpen(false);
      setAuthPassword('');

      notify(`Welcome, ${result.user.name}`);
    } catch (err) {
      notify(
        err instanceof Error
          ? err.message
          : 'Authentication failed'
      );
    }
  }

  async function sendPrediction() {
    if (!user) {
      setAuthOpen(true);
      return;
    }

    if (!prediction) {
      notify('Choose a runs bucket first');
      return;
    }

    try {
      await request('/api/matches/demo/predictions', {
        method: 'POST',
        body: JSON.stringify({
          innings: currentInnings,
          over: currentOver,
          bucket: prediction,
        }),
      });

      notify('Prediction locked for this over');
      refreshLeaderboard();
    } catch (err) {
      notify(
        err instanceof Error
          ? err.message
          : 'Could not submit prediction'
      );
    }
  }

  async function sendChat(event: React.FormEvent) {
    event.preventDefault();

    if (!user) {
      setAuthOpen(true);
      return;
    }

    if (!chatText.trim()) return;

    try {
      await request('/api/matches/demo/chat', {
        method: 'POST',
        body: JSON.stringify({
          text: chatText.trim(),
        }),
      });

      setChatText('');
    } catch (err) {
      notify(
        err instanceof Error ? err.message : 'Chat failed'
      );
    }
  }

  async function askMatch(event: React.FormEvent) {
    event.preventDefault();

    if (!user) {
      setAuthOpen(true);
      return;
    }

    if (!question.trim()) return;

    setAnswer('Thinking…');

    try {
      const result = await request<{ answer: string }>(
        '/api/matches/demo/ask',
        {
          method: 'POST',
          body: JSON.stringify({ question }),
        }
      );

      setAnswer(result.answer);
    } catch (err) {
      setAnswer(
        err instanceof Error
          ? err.message
          : 'Could not answer'
      );
    }
  }

  function logout() {
    localStorage.removeItem('krikbuzz-token');
    localStorage.removeItem('krikbuzz-user');

    setUser(null);
    notify('Signed out');
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="#top">
          <span className="brand-mark">
            <Activity size={19} />
          </span>
          <span>
            KRIKBUZZ<span className="brand-live">LIVE</span>
          </span>
        </a>

        <nav>
          <a className="active" href="#match">Match</a>
          <a href="#predictions">Predictions</a>
          <a href="#fans">Fan zone</a>
        </nav>

        <div className="top-actions">
          <div className={`live-pill ${connected ? 'online' : ''}`}>
            <span />
            {connected ? 'LIVE' : 'CONNECTING'}
          </div>

          {user ? (
            <button className="profile-chip" onClick={logout}>
              {user.name.slice(0, 1).toUpperCase()}
              <span>{user.name}</span>
            </button>
          ) : (
            <button
              className="login-btn"
              onClick={() => setAuthOpen(true)}
            >
              <LogIn size={15} />
              Sign in
            </button>
          )}
        </div>
      </header>

      <main id="top" className="main-wrap">
        <section className="hero-row">
          <div>
            <div className="eyebrow">
              <span className="eyebrow-dot" />
              THE GAME, IN REAL TIME
            </div>

            <h1>
              Every ball.
              <br />
              <em>Every moment.</em>
            </h1>

            <p className="hero-copy">
              Your live cricket universe — scores, fan predictions
              and AI-powered match intelligence.
            </p>
          </div>

          <div className="hero-art">
            <div className="orbit orbit-one" />
            <div className="orbit orbit-two" />

            <div className="hero-ball">
              <span>🏏</span>
            </div>

            <div className="hero-stat stat-top">
              <Radio size={14} />
              BALL-BY-BALL
            </div>

            <div className="hero-stat stat-bottom">
              <Zap size={14} />
              ZERO LAG FEEL
            </div>
          </div>
        </section>

        {error && (
          <div className="error-banner">
            <WifiOff size={16} />
            {error}. Start the API to connect to the demo match.
          </div>
        )}

        <section id="match" className="match-section">
          <div className="section-kicker">
            <span>01 / LIVE CENTRE</span>
            <span className="section-line" />
            <span className="section-meta">
              DEMO MATCH · AUTO UPDATING
            </span>
          </div>

          <div className="match-card">
            <div className="match-card-head">
              <div>
                <span className="live-label">
                  <i />
                  {score.status === 'COMPLETED'
                    ? 'MATCH COMPLETED'
                    : 'LIVE MATCH'}
                </span>

                <h2>
                  {match?.title || 'India vs Australia · Demo Match'}
                </h2>

                <p>
                  International · {currentInnings === 1
                    ? '1st innings'
                    : '2nd innings'} · Demo simulator
                </p>
              </div>

              <div className="match-actions">
                <span className="match-status">
                  <Wifi size={13} />
                  {connected ? 'Streaming' : 'Reconnecting'}
                </span>

                <button
                  className="icon-button"
                  title="Refresh score"
                  onClick={() => {
                    refreshScore();
                    refreshBalls();
                    refreshLeaderboard();
                  }}
                >
                  <Activity size={16} />
                </button>
              </div>
            </div>

            <div className="scoreboard">
              <div className="team-block">
                <div className="team-flag india">IND</div>

                <div>
                  <strong>INDIA</strong>
                  <span>
                    {currentInnings === 1 ? 'Batting' : '1st innings'}
                  </span>
                </div>
              </div>

              <div className="score-main">
                <div className="big-score">
                  {score.runs}
                  <span>/{score.wickets}</span>
                </div>

                <div className="overs-line">
                  {score.overs}
                  <span> OVERS</span>
                </div>
              </div>

              <div className="team-block team-right">
                <div>
                  <strong>AUSTRALIA</strong>
                  <span>
                    {currentInnings === 2 ? 'Batting' : 'Bowling'}
                  </span>
                </div>

                <div className="team-flag australia">AUS</div>
              </div>
            </div>

            <div className="score-stats">
              <div>
                <span>RUN RATE</span>
                <strong>{score.runRate.toFixed(2)}</strong>
              </div>

              <div>
                <span>LEGAL BALLS</span>
                <strong>{score.legalBalls}</strong>
              </div>

              <div>
                <span>
                  {currentInnings === 2 ? 'RUNS REQUIRED' : 'TARGET'}
                </span>
                <strong>
                  {currentInnings === 2
                    ? runsRequired
                    : target}
                </strong>
              </div>

              <div>
                <span>INNINGS</span>
                <strong>{currentInnings} / 2</strong>
              </div>
            </div>

            <div className="match-foot">
              <div className="last-ball">
                <span className="last-ball-label">
                  LAST DELIVERY
                </span>

                <strong>
                  {lastBall
                    ? lastBall.wicket
                      ? 'WICKET'
                      : lastBall.totalRuns === 0
                        ? 'DOT BALL'
                        : `${lastBall.totalRuns} RUN${
                            lastBall.totalRuns === 1 ? '' : 'S'
                          }`
                    : 'WAITING FOR FIRST BALL'}
                </strong>

                <span>
                  {lastBall
                    ? `${lastBall.bowler} to ${lastBall.batter}`
                    : 'The simulator will deliver a ball automatically.'}
                </span>
              </div>

              <div className="last-ball-badge">
                {lastBall
                  ? lastBall.wicket
                    ? 'W'
                    : lastBall.totalRuns
                  : '—'}
              </div>
            </div>

            <div className="score-stats innings-summary">
              <div>
                <span>INDIA · 1ST INNINGS</span>
                <strong>
                  {firstInnings.runs}/{firstInnings.wickets}
                </strong>
                <span>{firstInnings.overs} overs</span>
              </div>

              <div>
                <span>AUSTRALIA · 2ND INNINGS</span>
                <strong>
                  {secondInnings.runs}/{secondInnings.wickets}
                </strong>
                <span>{secondInnings.overs} overs</span>
              </div>
            </div>
          </div>
        </section>

        <div className="content-grid">
          <section className="panel feed-panel">
            <div className="panel-heading">
              <div>
                <span className="section-index">02 / THE ACTION</span>
                <h3>Ball-by-ball</h3>
              </div>

              <span className="feed-live">
                <span />
                LIVE FEED
              </span>
            </div>

            <div className="over-summary">
              {recentOvers.length ? (
                recentOvers.map(([key, items]) => (
                  <div className="over-group" key={key}>
                    <div className="over-title">
                      INNINGS {items[0].innings} · OVER {items[0].over + 1}
                    </div>

                    <div className="ball-chips">
                      {items.map((ball) => (
                        <span
                          key={ball.seq}
                          className={`ball-chip ${
                            ball.wicket
                              ? 'wicket'
                              : ball.totalRuns === 4
                                ? 'four'
                                : ball.totalRuns === 6
                                  ? 'six'
                                  : ''
                          }`}
                          title={`${ball.bowler} to ${ball.batter}`}
                        >
                          {ball.wicket ? 'W' : ball.totalRuns}
                        </span>
                      ))}
                    </div>

                    <span className="over-total">
                      {items.reduce(
                        (sum, ball) => sum + ball.totalRuns,
                        0
                      )}{' '}
                      runs
                    </span>
                  </div>
                ))
              ) : (
                <div className="empty-state">
                  Waiting for the first delivery…
                </div>
              )}
            </div>

            <div className="delivery-list">
              {[...balls].reverse().slice(0, 8).map((ball) => (
                <div className="delivery-row" key={ball.seq}>
                  <span className="delivery-over">
                    {ball.over + 1}.{ball.ball}
                  </span>

                  <span
                    className={`delivery-result ${
                      ball.wicket
                        ? 'red'
                        : ball.totalRuns >= 4
                          ? 'green'
                          : ''
                    }`}
                  >
                    {ball.wicket
                      ? 'WICKET'
                      : ball.totalRuns === 0
                        ? '•'
                        : `+${ball.totalRuns}`}
                  </span>

                  <div className="delivery-copy">
                    <strong>
                      {ball.bowler} to {ball.batter}
                    </strong>

                    <span>
                      {commentary[ball.seq] ||
                        ball.commentary ||
                        'Delivery recorded · commentary incoming'}
                    </span>
                  </div>

                  <span className="seq-tag">#{ball.seq}</span>
                </div>
              ))}
            </div>

            <button className="text-link" onClick={refreshBalls}>
              Refresh feed <ArrowDown size={14} />
            </button>
          </section>

          <div className="right-column">
            <section className="panel ai-panel">
              <div className="panel-heading">
                <div>
                  <span className="section-index">
                    03 / MATCH INTELLIGENCE
                  </span>

                  <h3>
                    <Sparkles size={18} />
                    Ask the match
                  </h3>
                </div>

                <span className="ai-tag">AI</span>
              </div>

              <p className="panel-desc">
                Ask a question. Get an answer grounded in the
                recorded match data.
              </p>

              <form className="ask-form" onSubmit={askMatch}>
                <input
                  aria-label="Ask about the match"
                  placeholder="Who is the top scorer?"
                  value={question}
                  onChange={(event) =>
                    setQuestion(event.target.value)
                  }
                />

                <button aria-label="Ask question">
                  <ArrowUpRight size={18} />
                </button>
              </form>

              {answer && (
                <div className="ai-answer">
                  <div>
                    <BrainCircuit size={15} />
                    MATCH DATA ANSWER
                  </div>

                  <p>{answer}</p>
                </div>
              )}

              <div className="quick-questions">
                <button
                  onClick={() =>
                    setQuestion('Who is the top scorer?')
                  }
                >
                  Top scorer <ChevronRight size={13} />
                </button>

                <button
                  onClick={() =>
                    setQuestion('What is the current score?')
                  }
                >
                  Current score <ChevronRight size={13} />
                </button>

                <button
                  onClick={() =>
                    setQuestion('How many wickets have fallen?')
                  }
                >
                  Wickets <ChevronRight size={13} />
                </button>
              </div>
            </section>

            <section
              id="predictions"
              className="panel prediction-panel"
            >
              <div className="panel-heading">
                <div>
                  <span className="section-index">
                    04 / PLAY ALONG
                  </span>

                  <h3>
                    <Flame size={18} />
                    Predict the over
                  </h3>
                </div>

                <span className="points-tag">10 PTS</span>
              </div>

              <p className="panel-desc">
                How many runs will the batting side score in
                over {currentOver + 1}?
              </p>

              <div className="prediction-options">
                {['0-5', '6-10', '11+'].map((value) => (
                  <button
                    key={value}
                    className={
                      prediction === value ? 'selected' : ''
                    }
                    onClick={() => setPrediction(value)}
                  >
                    <strong>{value}</strong>
                    <span>RUNS</span>

                    {prediction === value && (
                      <Check size={14} />
                    )}
                  </button>
                ))}
              </div>

              <button
                className="predict-submit"
                onClick={sendPrediction}
                disabled={score.status !== 'LIVE'}
              >
                Lock my prediction
                <ChevronRight size={16} />
              </button>

              <span className="prediction-note">
                10 points exact · 3 points adjacent · locks when
                over starts
              </span>
            </section>
          </div>
        </div>

        <section id="fans" className="fan-grid">
          <section className="panel leaderboard-panel">
            <div className="panel-heading">
              <div>
                <span className="section-index">
                  05 / THE CROWD
                </span>

                <h3>
                  <Trophy size={18} />
                  Fan leaderboard
                </h3>
              </div>

              <span className="muted-mini">ALL-TIME</span>
            </div>

            <div className="leader-list">
              {leaderboard.length ? (
                leaderboard.slice(0, 6).map((player, index) => (
                  <div
                    className="leader-row"
                    key={player.userId}
                  >
                    <span className={`rank rank-${index + 1}`}>
                      {String(index + 1).padStart(2, '0')}
                    </span>

                    <div className="leader-avatar">
                      {player.name.slice(0, 1).toUpperCase()}
                    </div>

                    <strong>{player.name}</strong>

                    <span className="leader-points">
                      {player.points} <small>PTS</small>
                    </span>
                  </div>
                ))
              ) : (
                <div className="empty-state">
                  Make your first prediction to enter the leaderboard.
                </div>
              )}
            </div>
          </section>

          <section className="panel chat-panel">
            <div className="panel-heading">
              <div>
                <span className="section-index">
                  06 / FAN ZONE
                </span>

                <h3>
                  <MessageCircle size={18} />
                  Match chat
                </h3>
              </div>

              <span className="chat-online">
                <span />
                FAN CHAT
              </span>
            </div>

            <div className="chat-messages">
              {chat.length ? (
                chat.slice(-30).map((message, index) => (
                  <div
                    className="chat-message"
                    key={`${message.id}-${index}`}
                  >
                    <div className="chat-avatar">
                      {message.name.slice(0, 1).toUpperCase()}
                    </div>

                    <div>
                      <strong>{message.name}</strong>
                      <p>{message.text}</p>
                    </div>
                  </div>
                ))
              ) : (
                <div className="empty-state chat-empty">
                  The stands are quiet. Start the conversation.
                </div>
              )}

              <div ref={chatEnd} />
            </div>

            <form className="chat-form" onSubmit={sendChat}>
              <input
                aria-label="Write a chat message"
                placeholder={
                  user
                    ? 'Share your match reaction…'
                    : 'Sign in to join the chat'
                }
                value={chatText}
                onChange={(event) =>
                  setChatText(event.target.value)
                }
                maxLength={500}
              />

              <button aria-label="Send chat message">
                <Send size={16} />
              </button>
            </form>

            <div className="chat-hint">
              <ShieldCheck size={12} />
              Be respectful · 5 messages per 10 seconds
            </div>
          </section>
        </section>

        <footer>
          <a className="brand footer-brand" href="#top">
            <span className="brand-mark">
              <Activity size={16} />
            </span>

            KRIKBUZZ<span className="brand-live">LIVE</span>
          </a>

          <span>BUILT FOR THE LOVE OF THE GAME.</span>

          <span>
            DEMO ENVIRONMENT ·{' '}
            <a
              href="https://github.com/shashank27122002/krikbuzz-live"
              target="_blank"
              rel="noreferrer"
            >
              SOURCE CODE <ArrowUpRight size={11} />
            </a>
          </span>
        </footer>
      </main>

      {toast && (
        <div className="toast" role="status">
          {toast}
        </div>
      )}

      {authOpen && (
        <div
          className="modal-backdrop"
          onClick={() => setAuthOpen(false)}
        >
          <div
            className="auth-modal"
            onClick={(event) => event.stopPropagation()}
          >
            <button
              className="modal-close"
              onClick={() => setAuthOpen(false)}
            >
              ×
            </button>

            <div className="brand-mark modal-mark">
              <Activity size={20} />
            </div>

            <span className="section-index">JOIN THE CROWD</span>

            <h2>
              {authMode === 'signup'
                ? 'Create your fan account'
                : 'Welcome back'}
            </h2>

            <p>
              Sign in to predict, chat and climb the leaderboard.
            </p>

            <form onSubmit={submitAuth}>
              {authMode === 'signup' && (
                <input
                  placeholder="Your name"
                  value={authName}
                  onChange={(event) =>
                    setAuthName(event.target.value)
                  }
                  required
                  minLength={1}
                />
              )}

              <input
                type="email"
                placeholder="Email address"
                value={authEmail}
                onChange={(event) =>
                  setAuthEmail(event.target.value)
                }
                required
              />

              <input
                type="password"
                placeholder="Password (8+ characters)"
                value={authPassword}
                onChange={(event) =>
                  setAuthPassword(event.target.value)
                }
                required
                minLength={8}
              />

              <button className="predict-submit">
                {authMode === 'signup'
                  ? 'Create account'
                  : 'Sign in'}

                <ChevronRight size={15} />
              </button>
            </form>

            <button
              className="auth-switch"
              onClick={() =>
                setAuthMode(
                  authMode === 'signup' ? 'login' : 'signup'
                )
              }
            >
              {authMode === 'signup'
                ? 'Already a member? Sign in'
                : 'New to Krikbuzz? Create an account'}
            </button>

            <div className="secure-note">
              <ShieldCheck size={13} />
              Passwords are securely hashed on the server.
            </div>
          </div>
        </div>
      )}

      {loading && (
        <div className="loading-cover">
          <div className="loader" />
          <span>CONNECTING TO THE PITCH</span>
        </div>
      )}
    </div>
  );
}

export default App;
