# How Bullseye looks

One typeface, a price line that ends in a dot, and one deep colour per share. Everything else stays out of the way.

All of it is in `app/globals.css`; the components only use its classes. There is no CSS library.

## Colour

A page, or one block of it, sets two numbers and the rest follows:

| Token | Meaning |
| --- | --- |
| `--h` | hue of the colour in use |
| `--c` | its strength |
| `--L`, `--m` | lightness of a field of colour and a damper; each theme has its own |
| `--tint` | the same colour for text and marks on the page |
| `--paper`, `--ink`, `--soft` | the page, its text, and quieter text |
| `--rule`, `--wash` | thin lines and light fills |
| `--up`, `--down` | gains and losses, never used for anything else |

`lib/hues.ts` holds the named colours and gives each sector its own. A share on tonight's list keeps the same colour on every page. The colour is written into the page by the server, so it is there from the first paint.

Rules:

- Colour covers a whole field (the top of a page, one of the three calls). It is not used for borders, badges or headline words.
- Text is white on a field, and `--ink` or `--soft` on the page. Contrast is at least 4.5 to 1 in both themes.
- A gain or a loss also has its sign, so colour is never the only clue.

## Type

Red Hat Display for headings and large numbers, Red Hat Text for the rest. Body text is 17px and nothing is under 13px. Headings are set tight and in sentence case. Numbers in columns use figures of equal width.

## The line

`lib/line.ts` draws every price line: the large one on the home page, a share's chart and the small ones in lists. A line ends in a dot, which is the latest price. On the home page the reader scrolls from half a year of prices into the next session, where the stop and the target appear at their true distance.

## Motion

- Things that respond to a press take under 300 ms; the few large moments take 500 to 900 ms. All of them ease out and can be interrupted.
- Anything that repeats stops when it leaves the screen.
- With "reduce motion" on, the page changes without moving. `lib/theme-boot.ts` sets `html.still` for that before the first paint.

## Layout

- `--edge` is the space at both sides, and `.wrap` applies it.
- Two layouts: up to 860px a phone, with tabs at the bottom; above it a header.
- Everything that can be pressed is at least 44px high.
- Wide tables scroll inside their own box. The page itself never scrolls sideways.
- A wide table keeps its first column in place (`components/site/Grid.tsx`). Nothing may show to the left of that column, and a column is either whole or gone at every resting place.
- Phones are also short: 375 by 553 is a real screen. The first screen has to work there, with nothing on top of anything else.
- A company's name wraps. It is never cut, and no letter of a price is.
- A hint in a field has to fit a phone 320px wide.
- All styles are global. Look for a class name before giving it to something new.

## Words

- Plain and short, in the reader's terms: "Sell at 191.50 or better", not "entry band".
- An order price is one that the exchange accepts: `orderPrice` in `lib/ui.ts`, and `order_price` in the backend for the emails. Both round to the same steps, so the site and the email always agree.
- A trading rule is shown in words, never as code.
- When something is missing, slow or partial, the page says so.
- Up to three calls a day. Never promise a number of calls, or a profit.
- Numbers that went against us are shown the same way as the others.
- Every page says: "Research, not investment advice. Bullseye is not SEBI-registered."

## Emails

They follow the same rules, in the light colours only, because mail programs change dark ones in their own ways. The colours stand once, in `backend/app/services/email_theme.py`. An email has to fit 320px without scrolling sideways: put a share's prices under its name, not in more columns.
