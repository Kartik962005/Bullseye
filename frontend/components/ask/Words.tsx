'use client';

import { Fragment, type ReactNode } from 'react';

import { Grid } from '@/components/site/Grid';

type Asker = (question: string) => void;

// A quoted snippet that reads like a question becomes a button that asks it.
function looksLikeAQuestion(text: string) {
  const t = text.trim().toLowerCase();
  if (t.length < 8 || t.length > 220 || !t.includes(' ')) return false;
  return (
    /^(backtest|back test|scan|screen|show|find|which|what|explain|analyze|analyse|compare|buy|sell|test|rank|list)\b/.test(t) ||
    /\b(crosses?|golden cross|death cross|gap up|gap down|moving average|stop[- ]?loss|breakout|mean[- ]reversion|momentum|rsi|macd|buy and hold|buy-and-hold)\b/.test(t)
  );
}

/** Keeps "20-day" on one line: a word joiner on both sides of its hyphen. */
export const joined = (text: string) => text.replace(/(\d)-(?=(?:day|week|month|year)\b)/g, '$1\u2060-\u2060');

function inline(text: string, onAsk?: Asker): ReactNode[] {
  return text.split(/(\*\*.+?\*\*|`[^`]+`|(?<![\w*])\*[^*\s][^*]*\*(?![\w*]))/g).map((part, i) => {
    if (/^\*\*.+\*\*$/.test(part)) return <strong key={i}>{inline(part.slice(2, -2), onAsk)}</strong>;
    if (/^\*[^*]+\*$/.test(part)) return <em key={i}>{part.slice(1, -1)}</em>;
    if (!/^`.+`$/.test(part)) return joined(part);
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
/** A line of a list: how far in it stands, its number if it has one, and its words. */
const ITEM = /^(\s*)(?:[-*•+]|(\d+)[.)])\s+(.*)$/;
/** Lines that only draw something: a rule across the page, the fence around code. */
const DRAWN = /^\s*(?:([-*_])(?:\s*\1){2,}|```.*)\s*$/;
const indentOf = (line: string) => line.length - line.trimStart().length;

/** An answer without its marks, for pasting it somewhere else. */
export const plainWords = (text: string) => text.replace(/\*\*(.+?)\*\*/g, '$1').replace(/`([^`\n]+)`/g, '$1');

/** An answer's text: paragraphs, headings, lists and tables. */
export const Words = ({ text, onAsk }: { text: string; onAsk?: Asker }) => (
  <div className="words">
    {blocksOf(
      text
        .replace(/<br\s*\/?>/gi, ' ')
        .replace(/\[([^\]\n]+)\]\([^)\n]*\)/g, '$1')
        .split('\n')
        .map(line => line.trimEnd()),
      onAsk,
    )}
  </div>
);

function blocksOf(lines: string[], onAsk?: Asker): ReactNode[] {
  const blocks: ReactNode[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const key = i;
    const item = line.match(ITEM);
    if (!line.trim() || DRAWN.test(line)) {
      i += 1;
    } else if (TABLE.test(line)) {
      const from = i;
      while (i < lines.length && TABLE.test(lines[i])) i += 1;
      blocks.push(<Table key={key} rows={lines.slice(from, i).filter(l => !/^\s*\|?\s*:?-{2,}/.test(l)).map(cells)} onAsk={onAsk} />);
    } else if (item) {
      const [items, next] = itemsFrom(lines, i, item);
      i = next;
      const List = item[2] ? 'ol' : 'ul';
      blocks.push(
        <List key={key} start={item[2] && item[2] !== '1' ? Number(item[2]) : undefined}>
          {items.map(([first, ...under], n) => (
            <li key={n}>
              {inline(first, onAsk)}
              {under.some(l => l.trim()) && blocksOf(under, onAsk)}
            </li>
          ))}
        </List>,
      );
    } else {
      const heading = line.match(/^\s*#{1,6}\s+(.*)$/);
      blocks.push(heading ? <h3 key={key}>{inline(heading[1].replace(/^\*\*(.+)\*\*$/, '$1'), onAsk)}</h3> : <p key={key}>{inline(line.replace(/^\s*(?:>\s*)?/, ''), onAsk)}</p>);
      i += 1;
    }
  }
  return blocks;
}

/** The items of the list that begins at a line, each with the lines that stand under it, and where the list ends. */
function itemsFrom(lines: string[], from: number, first: RegExpMatchArray): [items: string[][], next: number] {
  const deep = first[1].length;
  const items: string[][] = [];
  let i = from;
  while (i < lines.length) {
    // An empty line ends the list only when something else comes after it.
    let at = i;
    while (at < lines.length && !lines[at].trim()) at += 1;
    if (at === lines.length) break;
    const item = lines[at].match(ITEM);
    if (indentOf(lines[at]) > deep + 1 && items.length) items[items.length - 1].push(...lines.slice(i, at + 1));
    else if (item && Boolean(item[2]) === Boolean(first[2]) && item[1].length <= deep + 1) items.push([item[3]]);
    else break;
    i = at + 1;
  }
  return [items, i];
}

function Table({ rows: [head = [], ...body], onAsk }: { rows: string[][]; onAsk?: Asker }) {
  // A column of sentences is set like text, and one of numbers like numbers: "₹12.3 lakh crore" is a number.
  const said = (cell = '') => plainWords(cell).replace(/\b(?:lakh|crore)\b/gi, '').trim();
  const wordy = head.map((_, c) => c > 0 && body.some(row => /[a-z]{3}/i.test(said(row[c])) && said(row[c]).length > 14));
  return (
    <Grid name="The table" head={head.map((cell, c) => <Fragment key={c}>{inline(cell)}</Fragment>)} wordy={wordy}>
      {body.map((row, r) => (
        <tr key={r}>
          {row.map((cell, c) =>
            c ? (
              <td key={c} className={wordy[c] ? 'wordy' : undefined}>
                {inline(cell, onAsk)}
              </td>
            ) : (
              <th key={c} scope="row">
                {inline(cell, onAsk)}
              </th>
            ),
          )}
        </tr>
      ))}
    </Grid>
  );
}
