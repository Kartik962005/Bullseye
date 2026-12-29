// Company names as people say them: "HDFC Life", not "HDFC Life Insurance Company Limited".

const KNOWN: Record<string, string> = {
  '360ONE': '360 One WAM',
  ADANIPORTS: 'Adani Ports',
  APOLLOHOSP: 'Apollo Hospitals',
  BAJAJHLDNG: 'Bajaj Holdings',
  BPCL: 'Bharat Petroleum',
  CGPOWER: 'CG Power',
  CHOLAFIN: 'Cholamandalam Finance',
  CONCOR: 'Container Corporation',
  GROWW: 'Groww',
  HAL: 'Hindustan Aeronautics',
  HDFCAMC: 'HDFC AMC',
  HDFCLIFE: 'HDFC Life',
  HINDPETRO: 'Hindustan Petroleum',
  HUDCO: 'HUDCO',
  ICICIAMC: 'ICICI Prudential AMC',
  ICICIGI: 'ICICI Lombard',
  ICICILIFE: 'ICICI Life',
  IRCTC: 'IRCTC',
  IREDA: 'IREDA',
  IRFC: 'IRFC',
  LICHSGFIN: 'LIC Housing Finance',
  LICI: 'LIC',
  'M&MFIN': 'Mahindra Finance',
  MANIPALHOS: 'Manipal Hospitals',
  MCX: 'MCX',
  MOTHERSON: 'Samvardhana Motherson',
  MOTILALOFS: 'Motilal Oswal',
  OFSS: 'Oracle Financial Services',
  ONGC: 'ONGC',
  POWERGRID: 'Power Grid',
  PRISMOYO: 'OYO',
  RVNL: 'Rail Vikas Nigam',
  SBICARD: 'SBI Card',
  SBILIFE: 'SBI Life',
  SOLARINDS: 'Solar Industries',
  SUNPHARMA: 'Sun Pharma',
  TCS: 'TCS',
  TMCV: 'Tata Motors CV',
  TMPV: 'Tata Motors PV',
  TORNTPHARM: 'Torrent Pharma',
  UNIONBANK: 'Union Bank',
  UNITDSPR: 'United Spirits',
};

/** Of a name in capitals: "GLASS WALL SYSTEM" is no shout, and "SS RETAIL" keeps its initials. */
const PLAIN = new Set(['AIR', 'AND', 'BIO', 'FOOD', 'GAS', 'GOLD', 'HERO', 'HOME', 'LIFE', 'NEW', 'OIL', 'RAYS', 'TEA', 'WALL']);
const titled = (word: string) => (word === 'OF' ? 'of' : word.length > 4 || PLAIN.has(word) ? word[0] + word.slice(1).toLowerCase() : word);

export function shareName(symbol: string, company?: string | null): string {
  if (KNOWN[symbol]) return KNOWN[symbol];
  let name = (company || symbol)
    .replace(/\s*\b(limited|ltd)\b\.?/gi, '')
    .replace(/\s*\((india|bharat|i|e)\)/gi, '')
    .replace(/^the\s+(?=\S+\s)/i, '')
    .replace(/\s+/g, ' ')
    .replace(/[\s.,&-]+$/, '')
    .trim();
  if (!name) return symbol;
  if (name.includes(' ') && name === name.toUpperCase()) name = name.split(' ').map(titled).join(' ');
  return name;
}
