/** Guess which columns of an orders table are the customer, product, quantity and date. */

const USER = /^(customer|client|cliente|user|usuario|buyer|account|member|shopper)([ _-]?(id|code|email|name|key|no))?$|^(customer|client|cliente|user)[ _-]?\w*$/i;
const ITEM = /^(product|item|sku|producto|articulo|artículo|article|movie|title|book|offer)([ _-]?(id|code|name|key|no))?$|^(product|item|sku|producto)[ _-]?\w*$/i;
const VALUE = /^(qty|quantity|cantidad|units|unidades|rating|score|amount|importe|total|purchases|count)$/i;
const TIME = /(date|fecha|time|timestamp|day|dia|día|created|ordered)/i;

export interface ColumnGuess {
  user: string;
  item: string;
  value: string;
  time: string;
}

export function guessColumns(columns: readonly string[]): ColumnGuess {
  const take = (re: RegExp, skip: readonly string[]) => columns.find((c) => re.test(c) && !skip.includes(c)) ?? '';
  const user = take(USER, []);
  const item = take(ITEM, [user]);
  const value = take(VALUE, [user, item]);
  const time = take(TIME, [user, item, value]);
  return { user, item, value, time };
}
