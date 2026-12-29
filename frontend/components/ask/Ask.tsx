'use client';

import { useSearchParams } from 'next/navigation';
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import useSWR from 'swr';

import type { AskAiResponse, ChatMessage, ConversationSummary } from '@/app/ask-ai/types';
import { authHeaders, useAccount } from '@/components/account/Account';
import { Foot, SEBI } from '@/components/site/Closing';
import { SendIcon, StopIcon } from '@/components/site/Icons';
import { say } from '@/components/site/Say';
import { Window } from '@/components/site/Window';
import { takeCursor, typedEarly } from '@/lib/early';
import { paintPage } from '@/lib/hues';
import { hueOf } from '@/lib/market';
import { useMarket } from '@/lib/market-client';
import { shareName } from '@/lib/share-names';
import { isStill } from '@/lib/ui';
import { Results, type RuleState } from './Results';
import { plainWords, Words } from './Words';

const API = '/api/backend/api/v1';
// The server stops a scan of the whole market after 20 seconds; past this
// something is stuck, or the server is still waking up.
const PATIENCE = 75_000;

type Group = { name: string; about: string; asks: string[] };

const GROUPS: Group[] = [
  {
    name: 'Look something up',
    about: 'Prices, ratios and past returns, straight from the data.',
    asks: ['Compare HDFC Bank and ICICI Bank', 'What was the price of Infosys on 15 October 2024?'],
  },
  {
    name: 'Find shares',
    about: 'Say what you want, or ask for the biggest moves.',
    asks: ['Banks below their book value', 'Which shares rose the most this week?'],
  },
  {
    name: 'Test a rule',
    about: 'On five years of real prices, after costs, against just holding.',
    asks: ['If I buy TCS after it falls 5% in a week and sell on a 3% bounce, does it work?', 'Which large companies do best with a golden cross?'],
  },
  {
    name: 'Learn how it works',
    about: 'Plain answers, without the hype.',
    asks: ['Why can a strategy that wins 70% of trades still lose money?', 'What is a P/E ratio, and what counts as a good one?'],
  },
];

const groupsFor = (name: string, indian: boolean): Group[] => [
  { name: 'Look something up', about: 'Prices, ratios and past returns, straight from the data.', asks: [`How has ${name} done over the last year?`, indian ? `Is ${name} doing better than the Nifty?` : `How far is ${name} from its year high?`] },
  {
    name: 'Test a rule on it',
    about: 'On five years of real prices, after costs, against just holding.',
    asks: [`Backtest: buy ${name} when its RSI falls below 30, sell when it rises above 70`, `If I buy ${name} after it falls 5% in a week and sell on a 3% bounce, does it work?`],
  },
  { name: 'Understand it', about: 'What the company does and what could go wrong.', asks: [`What does ${name} do, and how does it make money?`, `What are the main risks for ${name}?`] },
];

const seconds = (ms: number) => {
  const s = Math.max(1, Math.round(ms / 1000));
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
};
const ago = (iso: string) => {
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  return hours < 24 ? `${hours} ${hours === 1 ? 'hour' : 'hours'} ago` : 'yesterday';
};
async function listChats(): Promise<ConversationSummary[]> {
  const response = await fetch(`${API}/ask-ai/conversations`, { headers: await authHeaders(), cache: 'no-store' });
  const answer = response.ok ? await response.json() : null;
  return Array.isArray(answer?.conversations) ? answer.conversations : [];
}
let count = 0;
const message = (role: ChatMessage['role'], content: string, more: Partial<ChatMessage> = {}): ChatMessage => ({ id: `m${++count}`, role, content, ...more });

/** The page, about the share its address names (/ask-ai?ticker=SWIGGY.NS&symbol=SWIGGY). */
export function AskFromUrl() {
  const params = useSearchParams();
  const ticker = params.get('ticker') ?? '';
  const symbol = params.get('symbol') ?? ticker.replace(/\.(NS|BO)$/, '');
  return <Ask key={ticker || symbol} ticker={ticker} symbol={symbol} />;
}

/** Questions about shares, answered from the data. */
export function Ask({ ticker = '', symbol = '', still }: { ticker?: string; symbol?: string; still?: boolean }) {
  const { ready, user, settings, signIn, openEmails } = useAccount();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [early] = useState(() => typedEarly('question'));
  const [text, setText] = useState(early?.text ?? '');
  const [busy, setBusy] = useState(false);
  const [conversation, setConversation] = useState<string | null>(null);
  const [listOpen, setListOpen] = useState(false);
  const [saving, setSaving] = useState<string | null>(null);
  const [saved, setSaved] = useState<string[]>([]);
  const field = useRef<HTMLTextAreaElement>(null);
  const thread = useRef<HTMLDivElement>(null);
  const waiting = useRef<AbortController | null>(null);
  useEffect(() => {
    if (early?.focus) takeCursor(field.current);
  }, [early]);

  // The market table holds Indian shares only: HAL is Hindustan Aeronautics there, and Halliburton in New York.
  const indian = !ticker || /\.(NS|BO)$/.test(ticker);
  const { market } = useMarket(Boolean(symbol));
  const share = indian ? market?.by.get(symbol) : undefined;
  const name = !symbol ? '' : indian ? (share?.name ?? shareName(symbol)) : (market?.others.find(other => other.ticker === ticker)?.name ?? symbol);
  useLayoutEffect(() => (share ? paintPage(hueOf(share)) : undefined), [share]);

  // ── The kept chats of someone who is signed in ──────────────────────────
  const { data: chats = [], mutate: loadChats } = useSWR(user ? `chats:${user.id}` : null, listChats, { revalidateOnFocus: false });

  const openChat = async (id: string) => {
    setListOpen(false);
    try {
      const response = await fetch(`${API}/ask-ai/conversations/${id}`, { headers: await authHeaders(), cache: 'no-store' });
      const answer = await response.json();
      if (!response.ok || !Array.isArray(answer.messages)) throw new Error();
      waiting.current?.abort();
      setConversation(id);
      setMessages(
        answer.messages.map((m: { role: ChatMessage['role']; content: string; data?: Partial<AskAiResponse> | null }) => message(m.role, m.content, { data: m.role === 'assistant' ? (m.data ?? undefined) : undefined })),
      );
      requestAnimationFrame(() => window.scrollTo(0, document.documentElement.scrollHeight));
    } catch {
      say('That chat did not open. Try again in a moment.');
    }
  };

  // ── Asking ──────────────────────────────────────────────────────────────
  const add = (...more: ChatMessage[]) => setMessages(now => [...now, ...more]);

  const ask = async (question: string) => {
    const prompt = question.trim();
    if (!prompt || busy) return;
    const history = messages
      .filter(m => !m.error)
      .slice(-10)
      .map(({ role, content }) => ({ role, content }));
    const stop = new AbortController();
    waiting.current = stop;
    let late = false;
    const timer = window.setTimeout(() => {
      late = true;
      stop.abort();
    }, PATIENCE);
    const from = performance.now();
    add(message('user', prompt));
    setText('');
    setBusy(true);
    if (matchMedia('(pointer: coarse)').matches) field.current?.blur();
    // The new question goes to the top of the screen and the answer unfolds under it.
    requestAnimationFrame(() => requestAnimationFrame(() => thread.current?.lastElementChild?.scrollIntoView({ block: 'start', behavior: isStill() ? 'auto' : 'smooth' })));
    try {
      const response = await fetch(`${API}/ask-ai/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(await authHeaders()) },
        signal: stop.signal,
        body: JSON.stringify({
          prompt,
          history,
          stocks: [],
          context: { current_page: 'ask-ai', selected_symbol: symbol || undefined, selected_ticker: ticker || undefined },
          conversation_id: conversation,
        }),
      });
      if (response.status === 429) throw new Error('That was a lot of questions in one minute. Wait a few seconds and ask again.');
      const answer = (await response.json().catch(() => ({}))) as AskAiResponse & { detail?: unknown };
      if (!response.ok) throw new Error(typeof answer.detail === 'string' ? answer.detail : 'That could not be answered. Try once more.');
      if (answer.success === false) throw new Error(answer.answer || 'No answer right now. Try again shortly.');
      if (answer.conversation_id) setConversation(answer.conversation_id);
      add(message('assistant', answer.answer || 'No answer came back.', { data: answer, thoughtMs: performance.now() - from }));
      if (answer.saved) void loadChats();
    } catch (error) {
      if (stop.signal.aborted && !late) add(message('assistant', 'Stopped.', { error: true, retryPrompt: prompt }));
      else
        add(
          message('assistant', late ? 'That took too long, so we stopped waiting. The server may have been waking up, and the next try should be quicker.' : error instanceof TypeError ? 'The server could not be reached. Check your connection and ask again.' : (error as Error).message, {
            error: true,
            retryPrompt: prompt,
          }),
        );
    } finally {
      window.clearTimeout(timer);
      if (waiting.current === stop) waiting.current = null;
      setBusy(false);
    }
  };
  useEffect(() => () => waiting.current?.abort(), []);

  const saveRule = async (answer: ChatMessage) => {
    const { strategy_json: rule, strategy_alert: alert } = answer.data ?? {};
    if (!rule) return;
    if (!user) {
      signIn({ mode: 'in' });
      return;
    }
    setSaving(answer.id);
    try {
      const asked = messages.slice(0, messages.indexOf(answer)).findLast(m => m.role === 'user')?.content;
      const response = await fetch(`${API}/strategies`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(await authHeaders()) },
        body: JSON.stringify({ name: (asked || 'My rule').slice(0, 80), nl_text: asked || 'My rule', strategy_json: rule, quality: alert?.quality, enabled: true }),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) {
        say(typeof result.detail === 'string' ? result.detail : 'It could not be saved. Try again.');
        return;
      }
      setSaved(ids => [...ids, answer.id]);
      if (settings && !settings.daily_stock_email_enabled) {
        // Rules travel with the evening email, so without it this one would stay silent.
        say('Saved. Turn on the evening email too, or it cannot reach you.');
        openEmails();
      } else say('Saved. You get an email on days when it fires.');
    } catch {
      say('It could not be saved. Try again.');
    } finally {
      setSaving(null);
    }
  };

  const fresh = () => {
    waiting.current?.abort();
    setConversation(null);
    setMessages([]);
    window.scrollTo(0, 0);
    field.current?.focus({ preventScroll: true });
  };

  // The field grows with what is typed.
  useLayoutEffect(() => {
    const box = field.current!;
    box.style.height = 'auto';
    box.style.height = `${Math.min(box.scrollHeight, 220)}px`;
  }, [text]);

  const live = messages.length > 0;
  const turns = useMemo(() => {
    const out: Array<{ id: string; question: string | null; answers: ChatMessage[] }> = [];
    for (const m of messages) {
      if (m.role === 'user') out.push({ id: m.id, question: m.content, answers: [] });
      else if (out.length) out[out.length - 1].answers.push(m);
      else out.push({ id: m.id, question: null, answers: [m] });
    }
    return out;
  }, [messages]);

  return (
    <main id="main" tabIndex={-1} className={live ? 'asks live' : 'asks'}>
      <section className="wrap fd">
        <h1>{symbol ? `Ask about ${name}` : 'Ask about any share'}</h1>
        {!live && <p className="lead">Test a trading rule, look up a price, or have an idea explained. Prices and tests use real market data.</p>}
      </section>

      {live && (
        <div className="wrap talk" ref={thread}>
          {turns.map((turn, i) => (
            <article key={turn.id} className="turn">
              {turn.question && <h2>{turn.question}</h2>}
              {turn.answers.map(answer => (
                <Reply key={answer.id} answer={answer} busy={busy} rule={saved.includes(answer.id) ? 'saved' : saving === answer.id ? 'saving' : 'new'} onAsk={ask} onSave={() => void saveRule(answer)} />
              ))}
              {busy && i === turns.length - 1 && <Thinking />}
            </article>
          ))}
        </div>
      )}

      <div className="cmpw">
        <form
          className="cmp"
          onSubmit={event => {
            event.preventDefault();
            void ask(text);
          }}
        >
          <label className="vh" htmlFor="question">
            Your question
          </label>
          <textarea
            id="question"
            ref={field}
            rows={1}
            maxLength={2000}
            enterKeyHint="send"
            placeholder={live ? 'Ask a follow-up' : symbol ? 'Is it near its year high?' : 'Does buying the dip work?'}
            value={text}
            data-still={still}
            onChange={event => setText(event.target.value)}
            onKeyDown={event => {
              if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
              event.preventDefault();
              void ask(text);
            }}
          />
          {busy ? (
            <button type="button" aria-label="Stop" onClick={() => waiting.current?.abort()}>
              <StopIcon />
            </button>
          ) : (
            <button type="submit" aria-label="Ask" disabled={!text.trim()}>
              <SendIcon />
            </button>
          )}
        </form>
        {live && (
          <div className="cmpf">
            <p>{SEBI}</p>
            <button type="button" onClick={fresh}>
              New chat
            </button>
            {chats.length > 0 && (
              <button type="button" onClick={() => setListOpen(true)}>
                Your chats
              </button>
            )}
          </div>
        )}
      </div>

      {!live && (
        <>
          <section className="wrap lists">
            {chats.length > 0 && (
              <div className="ls">
                <div>
                  <div>
                    <h2>Carry on</h2>
                    <p>Your chats of the last two days</p>
                  </div>
                  <ul>
                    {chats.slice(0, 5).map(chat => (
                      <li key={chat.id}>
                        <button type="button" className="lk" onClick={() => void openChat(chat.id)}>
                          {chat.title || 'A chat without a name'}
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            )}
            <div className="ls">
              {(symbol ? groupsFor(name, indian) : GROUPS).map(group => (
                <div key={group.name}>
                  <div>
                    <h2>{group.name}</h2>
                    <p>{group.about}</p>
                  </div>
                  <ul className="one">
                    {group.asks.map(question => (
                      <li key={question}>
                        <button type="button" className="lk" onClick={() => void ask(question)}>
                          {question}
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
            {ready && !user && (
              <p className="note">
                <button type="button" className="lk" onClick={() => signIn({ mode: 'in' })}>
                  Sign in
                </button>{' '}
                to keep your chats for two days.
              </p>
            )}
          </section>
          <Foot />
        </>
      )}

      {listOpen && (
        <Window title="Your chats" onClose={() => setListOpen(false)}>
          <ul className="chats">
            {chats.slice(0, 20).map(chat => (
              <li key={chat.id}>
                <button type="button" aria-current={chat.id === conversation || undefined} onClick={() => void openChat(chat.id)}>
                  <span>{chat.title || 'A chat without a name'}</span>
                  <small>{ago(chat.updated_at)}</small>
                </button>
              </li>
            ))}
          </ul>
          <p className="note">Chats are kept for two days.</p>
        </Window>
      )}
    </main>
  );
}

function Reply({ answer, busy, rule, onAsk, onSave }: { answer: ChatMessage; busy: boolean; rule: RuleState; onAsk: (question: string) => void; onSave: () => void }) {
  if (answer.error) {
    return (
      <div className="words" role="alert">
        <p>{answer.content}</p>
        {answer.retryPrompt && (
          <button type="button" className="lk" disabled={busy} onClick={() => onAsk(answer.retryPrompt!)}>
            Ask it again
          </button>
        )}
      </div>
    );
  }
  const { data, thoughtMs } = answer;
  const next = data?.suggestions?.slice(0, 4) ?? [];
  const copy = () =>
    navigator.clipboard.writeText(plainWords(answer.content)).then(
      () => say('Copied.'),
      () => say('Your browser did not allow copying.'),
    );
  return (
    <div aria-live="polite">
      <Words text={answer.content} onAsk={onAsk} />
      {data && <Results data={data} rule={rule} onSave={onSave} />}
      <p className="after">
        {thoughtMs !== undefined && <span>Answered in {seconds(thoughtMs)}</span>}
        <button type="button" className="lk" onClick={copy}>
          Copy the answer
        </button>
      </p>
      {next.length > 0 && (
        <div className="try">
          {next.map(question => (
            <button key={question} type="button" disabled={busy} onClick={() => onAsk(question)}>
              {question.replace(/\b([A-Z0-9&-]+)\.(?:NS|BO)\b/g, '$1')}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** What the answer is probably waiting on, by the time that has passed. */
function Thinking() {
  const [ms, setMs] = useState(0);
  useEffect(() => {
    const from = performance.now();
    const timer = window.setInterval(() => setMs(performance.now() - from), 500);
    return () => window.clearInterval(timer);
  }, []);
  const doing = ms < 2000 ? 'Reading your question' : ms < 6000 ? 'Getting the prices' : ms < 15000 ? 'Working out the numbers' : 'Still working. A rule on many shares takes up to 30 seconds';
  return (
    <p className="think" role="status">
      <i aria-hidden="true" />
      {doing}
    </p>
  );
}
