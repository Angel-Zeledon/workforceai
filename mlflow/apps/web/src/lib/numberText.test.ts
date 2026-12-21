import { afterEach, describe, expect, it } from 'vitest';
import { i18n } from '@/i18n';
import { booleanFrom, numberFrom, readNumber, readWhole } from './numberText';

afterEach(async () => {
  await i18n.changeLanguage('en');
});

describe('numberFrom', () => {
  it.each([
    ['', null],
    ['  ', null],
    ['12.5', 12.5],
    ['12,5', 12.5],
    ['-0,25', -0.25],
    ['1.234,5', 1234.5],
    ['1,234.5', 1234.5],
    ['1,234,567', 1234567],
    ['1.234.567', 1234567],
    ['1e-3', 0.001],
    ['abc', NaN],
    ['12,5,1', NaN],
    ['12 euros', NaN],
    ['Infinity', NaN],
  ])('reads %j as %s', (text, expected) => {
    expect(numberFrom(text)).toBe(expected);
  });

  it('reads one comma before three digits the way the language writes it', async () => {
    expect(numberFrom('1,500')).toBe(1500);
    await i18n.changeLanguage('es');
    expect(numberFrom('1,500')).toBe(1.5);
  });
});

describe('readNumber', () => {
  it('returns null only for an empty field and names the field when the text is not a number', async () => {
    expect(readNumber(' ', 'Budget')).toBeNull();
    expect(() => readNumber('abc', 'Budget')).toThrow('Budget');
    await i18n.changeLanguage('es');
    expect(() => readNumber('abc', 'Presupuesto')).toThrow('«Presupuesto»: escribe un número, por ejemplo 12,5.');
  });
});

describe('readWhole', () => {
  it.each([['1024', 1024], ['1.024', 1024], ['1,024', 1024], ['', null]])('reads %j as %s', (text, expected) => {
    expect(readWhole(text, 'Tokens')).toBe(expected);
  });
  it.each(['1.5', '12,5', 'many'])('refuses %j', (text) => {
    expect(() => readWhole(text, 'Tokens')).toThrow('“Tokens”: write a whole number, for example 10.');
  });
});

describe('booleanFrom', () => {
  it.each([['true', true], ['Sí', true], ['Verdadero', true], ['no', false], ['Falso', false], ['maybe', null], ['', null]])(
    'reads %j as %s',
    (text, expected) => expect(booleanFrom(text)).toBe(expected),
  );
});
