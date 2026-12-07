export const keyboardRows = ['qwertyuiop', 'asdfghjkl', 'zxcvbnm'];

export function normalizeKeys(input: string) {
  return [...new Set(input.toLowerCase().match(/[a-z]/g) ?? [])].sort().join('');
}

export function speakKey(key: string) {
  return key === ' ' ? 'Space' : key.toUpperCase();
}
