'use client';

import type { ReactNode } from 'react';

// A quoted snippet that reads like a question becomes a button that asks it.
function looksLikeAQuestion(text: string) {
  const t = text.trim().toLowerCase();
  if (t.length < 8 || t.length > 220 || !t.includes(' ')) return false;
  return (
    /^(backtest|back test|scan|screen|show|find|which|what|explain|analyze|analyse|compare|buy|sell|test|rank|list)\b/.test(t) ||
    /\b(crosses?|golden cross|death cross|gap up|gap down|moving average|stop[- ]?loss|breakout|mean[- ]reversion|momentum|rsi|macd|buy and hold|buy-and-hold)\b/.test(t)
  );
}

function inline(text: string, onAsk?: (question: string) => void): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`|(?<![\w*])\*[^*\s][^*]*\*(?![\w*]))/g).map((part, i) => {
    if (/^\*\*.+\*\*$/.test(part)) return <strong key={i}>{part.slice(2, -2)}</strong>;
    if (/^\*.+\*$/.test(part)) return <em key={i}>{part.slice(1, -1)}</em>;
    if (!/^`.+`$/.test(part)) return part;
    const code = part.slice(1, -1);
    return onAsk && looksLikeAQuestion(code) ? (
      <button key={i} type="button" className="run" title="Ask this" onClick={() => onAsk(code)}>
        {code}
      </button>
    ) : (
      <code key={i}>{code}</code>
    );
  });
}

const cells = (line: string) =>
  line
    .trim()
    .replace(/^\||\|$/g, '')
    .split('|')
    .map(cell => cell.trim());

const TABLE = /^\s*\|.*\|\s*$/;
const BULLET = /^\s*[-*•]\s+/;
const NUMBER = /^\s*\d+[.)]\s+/;

/** An answer's text: paragraphs, headings, lists and tables. */
export const Words = ({ text, onAsk }: { text: string; onAsk?: (question: string) => void }) => <div className="words">{blocksOf(text, onAsk)}</div>;

function blocksOf(text: string, onAsk?: (question: string) => void) {
  const lines = text.split('\n').map(line => line.trimEnd());
  const blocks: ReactNode[] = [];
  let i = 0;
  const take = (fits: (line: string) => boolean) => {
    const from = i;
    while (i < lines.length && fits(lines[i])) i += 1;
    return lines.slice(from, i);
  };
  while (i < lines.length) {
    const line = lines[i];
    const key = i;
    if (!line.trim()) {
      i += 1;
    } else if (TABLE.test(line)) {
      const [head, ...body] = take(l => TABLE.test(l))
        .filter(l => !/^\s*\|?\s*:?-{2,}/.test(l))
        .map(cells);
      blocks.push(
        <div key={key} className="sideways">
          <table className="tb2">
            <thead>
              <tr>{head?.map((cell, c) => <th key={c}>{inline(cell)}</th>)}</tr>
            </thead>
            <tbody>
              {body.map((row, r) => (
                <tr key={r}>{row.map((cell, c) => (c ? <td key={c}>{inline(cell, onAsk)}</td> : <th key={c} scope="row">{inline(cell, onAsk)}</th>))}</tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
    } else if (BULLET.test(line) || NUMBER.test(line)) {
      const kind = NUMBER.test(line) ? NUMBER : BULLET;
      const List = kind === NUMBER ? 'ol' : 'ul';
      blocks.push(
        <List key={key}>
          {take(l => kind.test(l)).map((item, n) => (
            <li key={n}>{inline(item.replace(kind, ''), onAsk)}</li>
          ))}
        </List>,
      );
    } else {
      const heading = line.match(/^#{1,4}\s+(.*)$/);
      blocks.push(heading ? <h3 key={key}>{inline(heading[1], onAsk)}</h3> : <p key={key}>{inline(line, onAsk)}</p>);
      i += 1;
    }
  }
  return blocks;
}
